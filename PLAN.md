# PromeFuzz Custom API Implementation: Complete Analysis & Documentation

## Table of Contents
1. [PromeFuzz Architecture Overview](#1-promefuzz-architecture-overview)
2. [Function Set Concept & Implementation](#2-function-set-concept--implementation)
3. [Custom API Integration Design](#3-custom-api-integration-design)
4. [Implementation Details](#4-implementation-details)
5. [Design Decisions & Trade-offs](#5-design-decisions--trade-offs)
6. [Multi-threading Behavior Analysis](#6-multi-threading-behavior-analysis)
7. [Stop Conditions & Termination Logic](#7-stop-conditions--termination-logic)
8. [Final Architecture](#8-final-architecture)

---

## 1. PromeFuzz Architecture Overview

### 1.1 Core Concept: Knowledge-Driven Fuzzing

PromeFuzz uses a **knowledge-driven approach** to generate fuzzing harnesses by leveraging:
- **API relationships**: Type compatibility, class membership, semantic relevance
- **Consumer code patterns**: Real-world API usage sequences
- **Coverage feedback**: Prioritizing untested functions

### 1.2 Key Components

```
├── Preprocessor: Extracts API information from source code
│   ├── api.pkl: All API functions in the project
│   ├── type_relev.pkl: Type compatibility relationships
│   ├── class_scope_relev.pkl: Class membership relationships
│   ├── call_scope_relev.pkl: Consumer usage patterns
│   └── semantic_relev.pkl: Function semantic relationships
│
├── Scheduler: Selects function sets for harness generation
│   ├── FunctionSet: Groups of correlated APIs (default: 8 functions)
│   ├── SchedStatistics: Progress tracking and coverage metrics
│   └── RelevanceCalculator: Scoring algorithm for function selection
│
├── Generator: Creates single harnesses for entire function sets
│   ├── InfoCollector: Gathers context for all functions in set
│   ├── LLMPrompter: Prompts LLM with collected information
│   └── FuzzDriver: Generated harness testing all functions
│
└── Worker System: Multi-threaded job execution
    ├── SchedJob: Function set scheduling
    ├── GenJob: Harness generation
    └── SanJob: Code sanitization and validation
```

### 1.3 Function Set Architecture

**Key Insight**: PromeFuzz generates **one harness per function set** that tests **ALL functions in the set together**.

```python
# Example Function Set: {API_A, API_B, API_C, API_D, API_E, API_F, API_G, API_H}
# Generated Harness:
int LLVMFuzzerTestOneInput(const uint8_t *data, size_t size) {
    // Test API_A (primary target)
    result_a = API_A(data[0]);

    // Test API_B, API_C, ... API_H (related functions for context)
    result_b = API_B(result_a);
    result_c = API_C(data[1], result_b);
    // ... all functions tested in single harness

    return 0;
}
```

**Architectural Constraints**:
- Function sets are **atomic units** - cannot distinguish primary vs secondary functions within a set
- All functions in a set are marked as "tested" after successful harness generation
- One function set = one harness = all functions tested together

---

## 2. Function Set Concept & Implementation

### 2.1 Function Set Class (`src/generator/scheduler.py:26-65`)

```python
class FunctionSet(APICollection):
    MAX_GEN_ROUNDS = 7  # Maximum generation attempts per function set

    def __init__(self, functions: list[APIFunction], increment_id: bool = True):
        self.remain_gen_rounds = self.MAX_GEN_ROUNDS
        self.id = self._new_id()  # Unique ID per function set
```

### 2.2 Scheduling Algorithm (`src/generator/scheduler.py:432-543`)

**Configuration**:
```python
FUNCTION_SET_SIZE = 8                    # Functions per set
TYPE_RELEV_WEIGHT = 2                    # Type compatibility weight
CLASS_SCOPE_RELEV_WEIGHT = 1             # Class membership weight
CALL_SCOPE_RELEV_WEIGHT = 3              # Consumer usage weight
SEMANTIC_RELEV_WEIGHT = 5                # Semantic/functional weight
COVRG_WEIGHT = 3                         # Coverage preference weight
```

**Algorithm**:
1. Start with placeholder function
2. For each slot in function set:
   - Calculate relevance sums for all candidate functions
   - Compute schedule scores: `(COVRG_WEIGHT * (1-coverage) + COMPX_WEIGHT * complexity + RELEV_WEIGHT * normalized_relevance) / total_weights`
   - Select highest scoring function
   - Add to function set and repeat
3. Remove placeholder and return function set

### 2.3 Statistics Tracking (`src/generator/scheduler.py:67-121`)

```python
class SchedStatistics:
    function_occurrences: dict[APIFunction, float]     # Count of appearances in harnesses
    function_tested: dict[APIFunction, bool]           # Boolean flag if tested at least once
    function_failed_times: dict[APIFunction, float]    # Count of generation failures
    deprecated_functions: list[APIFunction]            # Functions marked as untestable
```

---

## 3. Custom API Integration Design

### 3.1 Problem Statement

**User Intent**: Test only a subset of APIs (custom_api.json) while maintaining full project context for relevance calculations.

**Architecture Conflict**:
- Function sets are atomic units - if ANY function in a set is non-custom, the entire harness tests non-custom APIs
- System cannot distinguish between "primary target" and "supporting context" functions within a set
- Replacing full API collection with custom subset loses context needed for relevance calculations

### 3.2 Initial Implementation Problems

**Commit d3460dd Issue**:
```python
# PROBLEMATIC: Lost full context
api_collection = APICollection.load(custom_pkl)  # Only custom APIs
```

**What broke**:
- ✅ Scheduler only schedules custom APIs as primary targets
- ❌ **Lost context**: Full API collection unavailable for relevance calculations
- ❌ **Broken function sets**: Non-custom APIs with high relevance scores cannot be included
- ❌ **Poor harness quality**: Function sets lose semantic relationships with broader codebase

### 3.3 Solution Evolution

**Three approaches considered**:

#### Approach 1: Strict Custom Mode
- Only custom APIs in function sets
- **Pros**: Guarantees testing only custom APIs
- **Cons**: Poor harness quality, no contextual relationships

#### Approach 2: Dual Collection Strategy
- Separate collections for scheduling vs context
- **Pros**: Maintains context while limiting targets
- **Cons**: Complex parameter passing

#### Approach 3: Context-Aware Mode (Final Choice)
- First function (primary) from custom APIs only
- Subsequent functions from full collection for context
- **Pros**: Best of both worlds - custom targets + quality harnesses
- **Cons**: Harnesses test some non-custom APIs as secondary functions

---

## 4. Implementation Details

### 4.1 Core Changes Made

#### 4.1.1 CLI Layer (`cli/generate.py`)

**Before**:
```python
api_collection = APICollection.load("api.pkl")
if use_custom_api:
    api_collection = APICollection.load("custom_api.pkl")  # BROKE CONTEXT
```

**After**:
```python
# Load the full API collection for context
api_collection = APICollection.load("api.pkl")

if use_custom_api:
    # Load custom API subset for scheduling
    target_api_collection = APICollection.load("custom_api.pkl")
    target_api_count = target_api_collection.count
    logger.info(f"Loaded {target_api_collection.count} custom APIs out of {api_collection.count} total APIs")
else:
    target_api_collection = api_collection
    target_api_count = api_collection.count

# Pass both collections to scheduler
scheduler = Scheduler(
    api_collection=target_api_collection,      # Custom APIs to schedule
    full_api_collection=api_collection,        # Full context for relevance
    # ... other params
)
```

#### 4.1.2 Scheduler Layer (`src/generator/scheduler.py`)

**Constructor Enhancement**:
```python
def __init__(self,
    api_collection: APICollection,              # Custom APIs to schedule
    full_api_collection: APICollection,         # Full context for relevance
    # ... other params
):
    self.api_collection = api_collection         # Primary targets (custom subset)
    self.full_api_collection = full_api_collection  # Full context

    # CRITICAL: Use full collection for statistics tracking
    self.statistics = SchedStatistics(full_api_collection)
```

**Context-Aware Function Set Generation**:
```python
while function_set.count <= self.FUNCTION_SET_SIZE:
    # For the first function (base function), use only custom APIs (api_collection)
    # For subsequent functions, allow full context (full_api_collection)
    search_collection = self.api_collection if function_set.count == 1 else self.full_api_collection

    candidate_functions = [
        func for func in search_collection.safe_iter
        if ((not function_set.has(func)) and (func not in self.banned_APIs))
    ]
```

#### 4.1.3 Progress Tracking Fixes

**Progress Bars**:
```python
# Use target_api_count (custom APIs) for completion tracking
scheduler.func_cover_progress_bar = tqdm(
    total=target_api_count,  # Not full API count
    desc=("[ALL-COVER MODE] Generating Fuzz Drivers"),
    unit="tested functions",
)
```

**Stop Condition**:
```python
@property
def all_functions_occurred(self) -> bool:
    return (
        self.statistics.total_tested + len(self.statistics.deprecated_functions)
        >= self.api_collection.count  # Custom API count only
    )
```

#### 4.1.4 Function Set Size Logic

**Fixed Validation**:
```python
# Check against full API collection, not custom subset
if Scheduler.FUNCTION_SET_SIZE > api_collection.count:
    logger.warning(f"Function set size ({Scheduler.FUNCTION_SET_SIZE}) larger than available functions ({api_collection.count})")
    Scheduler.FUNCTION_SET_SIZE = api_collection.count
```

### 4.2 Worker System Integration

**No changes required** - workers automatically use the enhanced scheduler functionality:

```python
# SchedJob (worker.py:62)
target_functions = self.scheduler.schedule()  # Gets context-aware function sets

# SanJob success (worker.py:194)
self.scheduler.record_functions_occurrence(actual_targets)  # Updates progress

# SanJob failure (worker.py:214-217)
self.scheduler.record_functions_failed(missed_targets)  # Tracks failures
```

---

## 5. Design Decisions & Trade-offs

### 5.1 Dual Collection vs Context-Aware

**Initial Plan**: Dual Collection Strategy
```python
scheduler = Scheduler(
    api_collection=custom_api_collection,      # For scheduling
    full_api_collection=full_api_collection,   # For context
)
```

**Problem**: Added complexity with two collection parameters

**Final Decision**: Simplified approach
```python
# Cleaner: api_collection = full collection, target_api_collection = custom subset
api_collection = APICollection.load("api.pkl")               # Always full collection
target_api_collection = custom_subset if custom_mode else api_collection
```

**Why chosen**: Simpler interface, maintains existing code patterns

### 5.2 Strict vs Context-Aware Mode

**Evaluation Criteria**:
1. **User Intent Satisfaction**: Must test custom APIs as primary targets
2. **Harness Quality**: Better harnesses with contextual functions
3. **Implementation Complexity**: Simpler is better
4. **Backward Compatibility**: Don't break existing functionality

**Decision Matrix**:
| Approach | User Intent | Harness Quality | Complexity | Compatibility |
|----------|-------------|-----------------|------------|---------------|
| Strict Mode | ✅ Perfect | ❌ Poor | ✅ Simple | ✅ Full |
| Context-Aware | ✅ Good | ✅ Excellent | ⚠️ Medium | ✅ Full |
| Dual Collection | ✅ Good | ✅ Good | ❌ Complex | ⚠️ Some |

**Final Choice**: Context-Aware Mode
- **Primary benefit**: High-quality harnesses that thoroughly test custom APIs with relevant context
- **Acceptable trade-off**: Some non-custom APIs included as secondary functions
- **User control**: Can use custom_api.json to focus testing while maintaining quality

### 5.3 Statistics Collection Strategy

**Option 1**: Track only custom APIs
```python
self.statistics = SchedStatistics(api_collection)  # Custom subset only
```
**Problem**: Incomplete coverage tracking, broken relevance calculations

**Option 2**: Track all APIs (chosen)
```python
self.statistics = SchedStatistics(full_api_collection)  # Full context
```
**Benefit**: Complete project-wide statistics, accurate progress tracking

### 5.4 Multi-threading vs Single-threading

**Issue Discovered**: Multiple function sets scheduled simultaneously for same custom API

**Options Considered**:
1. **Add scheduling locks**: Prevent duplicate API scheduling
2. **Keep current behavior**: Allow duplicates for robustness
3. **Add configuration option**: Let users choose

**Decision**: Keep current behavior
**Reasoning**:
- Robustness: If one generation fails, others might succeed
- LLM unreliability: Multiple attempts increase success rate
- Performance: Fast completion once any attempt succeeds
- User observed: System stops quickly after first success

### 5.5 Exit Behavior Optimization

**Issue**: System waited for all tasks after stop condition met

**Original Code**:
```python
_multi_thread_run(_stop_condition)  # Exits when condition met
with ProgressTitle("Generation done, waiting..."):
    pass                            # Added unnecessary waiting
exit(0)                            # Delayed exit
```

**Fixed Code**:
```python
_multi_thread_run(_stop_condition)  # Exits when condition met
with ProgressTitle("Generation done, waiting..."):
    exit(0)                         # Immediate exit
```

**Reasoning**: Once stop condition satisfied (custom API tested), no need to wait for failing tasks

---

## 6. Multi-threading Behavior Analysis

### 6.1 Concurrent Scheduling Issue

**Scenario**: 1 custom API, 5 thread pool size

**Timeline**:
```
T0: Custom API not tested yet, all_functions_occurred = False
T1: Thread 1,2,3,4,5 all call scheduler.schedule() simultaneously
T2: All threads select same custom API as primary function (highest score)
T3: 5 function sets created: [{custom_api, context1...}, {custom_api, context2...}, ...]
T4: Thread 1 succeeds, custom API marked as tested
T5: Stop condition becomes True, remaining tasks cancelled
```

**Result**: ~17 function sets generated before first success

### 6.2 Thread Safety Analysis

**Existing Protections**:
```python
# FunctionSet ID generation (thread-safe)
lock = threading.Lock()
with FunctionSet.lock:
    FunctionSet.gen_count += 1

# Statistics updates (thread-safe)
with self.lock:
    self.statistics.total_tested += 1
    self.stagnation_counter = self.STAGNATION_THRESHOLD
```

**Missing Protection**:
- No locks in `schedule_normal()` function selection
- Multiple threads can select same APIs simultaneously
- Race condition between scheduling and testing completion

**Design Decision**: Accept race condition for robustness
- Pro: Increases success rate when LLM generation unreliable
- Con: Generates duplicate function sets
- Mitigation: Fast exit once any attempt succeeds

### 6.3 Stagnation Detection

**Purpose**: Prevent infinite loops when no progress made

**Implementation**:
```python
STAGNATION_THRESHOLD = 10

# Reset on progress
if not self.statistics.function_tested[func]:
    self.stagnation_counter = self.STAGNATION_THRESHOLD  # Reset to 10

# Decrement on every attempt
self.stagnation_counter -= 1  # Both success and failure

# Stop condition
if scheduler.stagnation_counter < 0 and scheduler.STAGNATION_THRESHOLD > 0:
    logger.error("Stagnation detected, stopping the generation.")
    return True
```

**Effectiveness**: Prevents infinite retries when custom APIs consistently fail

---

## 7. Stop Conditions & Termination Logic

### 7.1 Complete Stop Condition Analysis

**Primary Stop Condition** (`cli/generate.py:529`):
```python
def _stop_condition():
    if scheduler.all_functions_occurred:  # All custom APIs tested/deprecated
        return True
```

**Implementation** (`scheduler.py:345-348`):
```python
@property
def all_functions_occurred(self) -> bool:
    return (
        self.statistics.total_tested + len(self.statistics.deprecated_functions)
        >= self.api_collection.count  # Custom API count
    )
```

### 7.2 Success Path: Function Testing

**Trigger**: `worker.py:194`
```python
# When harness generation succeeds
self.scheduler.record_functions_occurrence(actual_targets)
```

**Updates** (`scheduler.py:291-296`):
```python
if not self.statistics.function_tested[func]:
    self.statistics.total_tested += 1          # Increment tested count
    self.statistics.function_tested[func] = True
    self.stagnation_counter = self.STAGNATION_THRESHOLD  # Reset stagnation
```

### 7.3 Failure Path: Function Deprecation

**Trigger**: `worker.py:214-217`
```python
# When harness generation fails completely
self.scheduler.record_functions_failed(
    self.fuzz_driver.function_set.funcs,
    increment=self.scheduler.FUNCTION_FAILTIMES_IF_DRIVER_FAIL,  # 1.0
)
```

**Updates** (`scheduler.py:326-334`):
```python
self.statistics.function_failed_times[func] += increment
if self.statistics.function_failed_times[func] > self.FUNCTION_FAIL_THRESHOLD:  # 5.0
    logger.warning(f"Function {func.name} deprecated after {self.FUNCTION_FAIL_THRESHOLD} failures")
    self.statistics.deprecated_functions.append(func)
```

### 7.4 Stagnation Detection

**Implementation** (`cli/generate.py:532-535`):
```python
if scheduler.stagnation_counter < 0 and scheduler.STAGNATION_THRESHOLD > 0:
    logger.error("Stagnation detected, stopping the generation.")
    return True
```

**Trigger Conditions**:
- 10 consecutive scheduling attempts with no new functions tested
- Applies to both success and failure cases

### 7.5 Termination Scenarios for Custom APIs

**Single Custom API Example**:

**Scenario 1: Quick Success** ✅
```
1. Function set 1 contains custom API
2. Harness generation succeeds
3. custom API marked as tested
4. total_tested (1) + deprecated (0) >= api_collection.count (1)
5. Stop condition = True, system exits
```

**Scenario 2: Multiple Failures then Success** ⚠️
```
1. Function sets 1-5 all contain custom API
2. Sets 1-4 fail generation (failed_times = 4.0)
3. Set 5 succeeds, custom API marked as tested
4. Stop condition = True, system exits
```

**Scenario 3: Complete Failure** ❌
```
1. Function sets 1-5 all fail (failed_times = 5.0)
2. Custom API marked as deprecated
3. total_tested (0) + deprecated (1) >= api_collection.count (1)
4. Stop condition = True, system exits
```

**Scenario 4: Stagnation** 🛑
```
1. 10 consecutive attempts with no progress
2. Stagnation counter reaches -1
3. Stagnation stop condition = True, system exits
```

---

## 8. Final Architecture

### 8.1 Complete Data Flow

```
Custom API Mode Enabled:
┌─────────────────┐    ┌──────────────────┐    ┌─────────────────┐
│ custom_api.json │───▶│ custom_api.pkl   │───▶│ target_api_     │
│ (User subset)   │    │ (Preprocessed)   │    │ collection      │
└─────────────────┘    └──────────────────┘    └─────────────────┘
                                                         │
┌─────────────────┐    ┌──────────────────┐              │
│ Full project    │───▶│ api.pkl          │───▶          ▼
│ source code     │    │ (All APIs)       │    ┌─────────────────┐
└─────────────────┘    └──────────────────┘    │ Scheduler       │
                                               │ ┌─────────────┐ │
┌─────────────────┐    ┌──────────────────┐    │ │ Primary:    │ │
│ Relevance data  │───▶│ *_relev.pkl      │───▶│ │ Custom APIs │ │
│ (Preprocessed)  │    │ (Relationships)  │    │ │             │ │
└─────────────────┘    └──────────────────┘    │ │ Context:    │ │
                                               │ │ Full APIs   │ │
                                               │ └─────────────┘ │
                                               └─────────────────┘
                                                         │
                                                         ▼
                                               ┌─────────────────┐
                                               │ Function Sets   │
                                               │ {custom_api,    │
                                               │  context_apis}  │
                                               └─────────────────┘
                                                         │
                                                         ▼
                                               ┌─────────────────┐
                                               │ Generated       │
                                               │ Harnesses       │
                                               └─────────────────┘
```

### 8.2 Key Benefits Achieved

1. **User Intent Satisfied**: Custom APIs are primary targets in every function set
2. **Context Preserved**: Full project relationships maintained for high-quality harnesses
3. **Accurate Progress**: Completion based on custom API coverage only
4. **Backward Compatible**: No changes to existing workflows when custom API not used
5. **Robust Execution**: Multi-threading with graceful failure handling
6. **Fast Completion**: Immediate exit when custom APIs tested

### 8.3 Usage Examples

**Single Custom API**:
```bash
# Results in 1 function set: {custom_api, 7_context_apis}
# Stops after custom_api successfully tested
./PromeFuzz.py generate --use-custom-api
```

**Multiple Custom APIs**:
```bash
# Results in multiple function sets, each starting with different custom API
# Stops when all custom APIs tested or deprecated
./PromeFuzz.py generate --use-custom-api
```

### 8.4 Performance Characteristics

**Single Custom API** (observed):
- Function sets generated: ~17 (due to multi-threading)
- Successful harnesses: 1
- Time to completion: ~3-5 minutes (depending on LLM speed)
- System behavior: Fast exit after first success

**Multiple Custom APIs** (estimated):
- Function sets generated: ~custom_count × thread_pool_size
- Successful harnesses: ≥ custom_count
- Time to completion: Scales with number of custom APIs
- System behavior: Continues until all custom APIs covered

### 8.5 Configuration Options

**Core Settings** (`scheduler.py`):
```python
FUNCTION_SET_SIZE = 8              # Functions per harness
STAGNATION_THRESHOLD = 10          # Max attempts without progress
FUNCTION_FAIL_THRESHOLD = 5        # Failures before deprecation
```

**CLI Options**:
```bash
--use-custom-api                   # Enable custom API mode
--clear-state                      # Reset previous progress
-D                                 # Debug mode
-F config.toml                     # Configuration file
```

---

## Summary

This implementation successfully integrates custom API functionality into PromeFuzz while maintaining the framework's core strengths. The context-aware approach ensures high-quality harness generation by combining targeted testing of user-specified APIs with the full project context needed for meaningful function relationships.

The solution handles the fundamental architectural challenge of PromeFuzz's atomic function sets by making the first function in each set a custom API while allowing contextual functions to be selected from the full API collection. This preserves the knowledge-driven approach that makes PromeFuzz effective while giving users fine-grained control over testing focus.

The multi-threaded execution model provides robustness against LLM generation failures while ensuring fast completion once custom APIs are successfully tested. The comprehensive stop conditions prevent infinite loops and provide clear termination criteria based on testing progress.