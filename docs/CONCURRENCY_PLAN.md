# Detailed Plan: Eliminate Remaining Database Lock Errors

## **Root Cause Analysis**

Based on my investigation, you still have **database lock errors** because there are **4 remaining multi-step operations** that open multiple SQLite connections sequentially. Each connection acquisition can fail with "database is locked" under concurrent load.

---

## **Identified Issues**

### **Issue 1: `create_timer()` - Line 738-767**
**Current Code:**
```python
async def create_timer(self, workflow_id: str, fire_at: datetime) -> None:
    timer_id = self._create_id()
    
    await self.create_event(...)  # Opens Connection 1, commits, closes
    await self.execute(...)        # Opens Connection 2, commits, closes
```

**Problem:** Two separate connection acquisitions for a logical atomic operation.

**Impact:** High - called frequently for workflow sleeps (`ctx.sleep()`)

---

### **Issue 2: `rotate_workflow_driver()` - Line 787-827**
**Current Code:**
```python
async def rotate_workflow_driver(self, workflow_id: str) -> None:
    id = self._create_id()
    
    workflow = await self.get_workflow_info(workflow_id)  # Connection 1
    
    async with self._connect() as conn:  # Connection 2
        await conn.execute(...)  # UPDATE tasks
        await conn.execute(...)  # INSERT tasks
        await conn.commit()
```

**Problem:** `get_workflow_info()` opens a separate connection before the main transaction block.

**Impact:** Critical - called on every activity/timer/signal completion

---

### **Issue 3: `recreate_workflow_task()` - Line 218-238**
**Current Code:**
```python
async def recreate_workflow_task(self, workflow_id: str) -> None:
    task_id = self._create_id()
    
    workflow = await self.get_workflow_info(workflow_id)  # Connection 1
    
    await self.execute(task_sql, task_params)  # Connection 2
```

**Problem:** Read and write in separate connections.

**Impact:** Medium - used for workflow retries

---

### **Issue 4: `busy_timeout` Too Low - Line 53**
**Current Setting:**
```python
await conn.execute("PRAGMA busy_timeout = 5000")  # 5 seconds
```

**Problem:** Under high contention with many workers, 5 seconds may not be enough wait time before giving up.

**Impact:** High - affects all database operations

---

### **Issue 5: Potential Issue in `create_signal_event()` - Line 319-367**
**Current Code:**
```python
async def create_signal_event(...):
    row = await self.fetchone(...)  # Connection 1
    # ... validation ...
    await self.execute(...)          # Connection 2
```

**Problem:** Validation read in separate connection from write.

**Impact:** Low - less frequently called, but inconsistent under concurrent modifications

---

## **Comprehensive Fix Strategy**

### **Fix 1: Consolidate `create_timer()`**

**Change Type:** Consolidate two operations into single connection block

**Before:**
```python
await self.create_event(workflow_id, "TIMER_SCHEDULED", {...})
await self.execute("INSERT INTO tasks ...", ...)
```

**After:**
```python
async with self._connect() as conn:
    # Insert event
    await conn.execute(
        "INSERT INTO events (workflow_id, type, payload) VALUES (?, 'TIMER_SCHEDULED', ?)",
        (workflow_id, json.dumps({...}))
    )
    # Insert task
    await conn.execute(
        "INSERT INTO tasks (...) VALUES (...)",
        (timer_id, workflow_id, fire_at)
    )
    await conn.commit()
```

**Benefit:** Atomic timer creation, eliminates 1 connection acquisition

---

### **Fix 2: Consolidate `rotate_workflow_driver()`**

**Change Type:** Move read inside transaction block

**Before:**
```python
workflow = await self.get_workflow_info(workflow_id)  # Separate connection
async with self._connect() as conn:
    # Use workflow["name"]
```

**After:**
```python
async with self._connect() as conn:
    # Read workflow name inline
    cursor = await conn.execute(
        "SELECT name FROM workflows WHERE id = ?",
        (workflow_id,)
    )
    row = await cursor.fetchone()
    if not row:
        raise WorkflowNotFoundError(...)
    workflow_name = row["name"]
    
    # UPDATE + INSERT using workflow_name
    await conn.execute("UPDATE tasks SET status = 'COMPLETED' ...")
    await conn.execute("INSERT INTO tasks (...) VALUES (...)")
    await conn.commit()
```

**Benefit:** All operations atomic, read + write consistent

---

### **Fix 3: Consolidate `recreate_workflow_task()`**

**Change Type:** Same pattern as Fix 2

**Implementation:**
```python
async with self._connect() as conn:
    # Get workflow name
    cursor = await conn.execute(
        "SELECT name FROM workflows WHERE id = ?",
        (workflow_id,)
    )
    row = await cursor.fetchone()
    if not row:
        raise WorkflowNotFoundError(...)
    
    # Insert task
    await conn.execute(
        "INSERT INTO tasks (...) VALUES (...)",
        (task_id, workflow_id, row["name"])
    )
    await conn.commit()
```

---

### **Fix 4: Increase `busy_timeout`**

**Change Type:** Configuration increase

**Before:**
```python
await conn.execute("PRAGMA busy_timeout = 5000")  # 5 seconds
```

**After:**
```python
await conn.execute("PRAGMA busy_timeout = 30000")  # 30 seconds
```

**Rationale:**
- SQLite will retry for 30s before giving "database is locked"
- Most transactions complete in milliseconds
- Only affects timeout on true deadlocks
- Gives more breathing room under burst load

---

### **Fix 5: Consolidate `create_signal_event()`**

**Change Type:** Optional - move validation inside transaction

**Implementation:**
```python
async with self._connect() as conn:
    # Verify workflow exists and is running
    cursor = await conn.execute(
        "SELECT id, status FROM workflows WHERE id = ?",
        (workflow_id,)
    )
    row = await cursor.fetchone()
    if not row:
        raise WorkflowNotFoundError(...)
    if row["status"] != "RUNNING":
        raise RuntimeError(...)
    
    # Create signal event
    await conn.execute(
        "INSERT INTO events (...) VALUES (...)",
        (workflow_id, json.dumps(signal_payload))
    )
    await conn.commit()
```

---

## **Implementation Order (Priority)**

1. **Fix 4 (busy_timeout)** - Quick win, reduces errors immediately ⚡
2. **Fix 2 (rotate_workflow_driver)** - Most frequently called 🔥
3. **Fix 1 (create_timer)** - High frequency operation 🔥
4. **Fix 3 (recreate_workflow_task)** - Medium frequency
5. **Fix 5 (create_signal_event)** - Nice-to-have for consistency

---

## **Testing Strategy**

After fixes are applied:

### **1. Run Load Tests**
```bash
pytest tests/test_load.py -v -s
```
**Expected:** All 5 tests pass with 0 lock errors

### **2. Stress Test with More Workers**
Create a new test with 32 workers and 100 workflows to really push the limits:
```python
@pytest.mark.asyncio
async def test_extreme_contention():
    """32 workers competing for 100 workflows."""
    num_workflows = 100
    num_workers = 32
    worker_duration = 10.0
    # ... run test ...
    assert metrics.db_lock_errors == 0
```

### **3. Monitor Real Workload**
Add logging around lock errors in production:
```python
except Exception as e:
    if "database is locked" in str(e).lower():
        logger.error(f"DB LOCK ERROR in {method_name}: {e}")
```

---

## **Expected Outcomes**

After all fixes:

✅ **Zero "database is locked" errors** under concurrent load  
✅ **Atomic multi-step operations** (no partial state)  
✅ **Better throughput** (fewer retries, less contention)  
✅ **Sub-100ms P99 latency** for task claiming  
✅ **Scalable to 16+ workers** on single SQLite instance  

---

## **Alternative: When to Switch to PostgreSQL**

Consider PostgreSQL if:

- ❌ Still seeing lock errors after all fixes
- ❌ Need >20 concurrent workers
- ❌ Need distributed workers across machines
- ❌ Need >1000 workflows/sec throughput
- ❌ Need sub-10ms task claiming latency

Otherwise, **optimized SQLite is sufficient** for most use cases.

---

## **Code Changes Summary**

| File | Lines | Methods to Change | Complexity |
|------|-------|-------------------|------------|
| db.py | ~53 | `busy_timeout` pragma | Trivial |
| db.py | ~738-767 | `create_timer()` | Simple |
| db.py | ~787-827 | `rotate_workflow_driver()` | Medium |
| db.py | ~218-238 | `recreate_workflow_task()` | Simple |
| db.py | ~319-367 | `create_signal_event()` | Simple |

**Total:** 5 methods, ~60-80 lines of changes

---

## **Risk Assessment**

| Risk | Mitigation |
|------|------------|
| Breaking existing behavior | All changes preserve exact same SQL logic, just consolidate connections |
| Data corruption | All changes are more atomic than before, reducing risk |
| Performance regression | Fewer connection acquisitions = better performance |
| Test failures | Load tests validate all scenarios |

**Overall Risk:** Low ✅

---

**Ready to implement?** I can provide the exact code changes for each fix once you enable file editing tools.