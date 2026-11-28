/**
 ********************************************************************************
 * @file    Profiler.cpp
 * @author  Christy
 * @date    Jan 28, 2026
 * @brief   Prints a table of every FreeRTOS task (state, priority, stack high
 *          water mark, CPU usage) and the heap, every 2 s while profileSystem
 *          is true (debug commands "profile" / "stop profiling").
 ********************************************************************************
 */

/************************************
 * INCLUDES
 ************************************/
#include "ProfilerTask.hpp"
#include "SystemDefines.hpp"
#include "CubeTask.hpp"
#include <cstring>
#include <cstdio>

/************************************
 * PRIVATE MACROS AND DEFINES
 ************************************/
// vTaskList / vTaskGetRunTimeStats write about 35 characters per task
// (name padded to configMAX_TASK_NAME_LEN - 1, then tab separated numbers).
constexpr size_t PROFILER_BYTES_PER_TASK = 48;
constexpr size_t PROFILER_BUFFER_SIZE = PROFILER_MAX_TASKS * PROFILER_BYTES_PER_TASK;

/************************************
 * VARIABLES
 ************************************/
bool profileSystem = false;

namespace {
    // Static, not on the 512-word task stack: 32 tasks need about 1.5 kB of text
    char listBuffer[PROFILER_BUFFER_SIZE];
    TaskProfile profiles[PROFILER_MAX_TASKS];

    // Copy the padded name field (up to the first tab) and trim trailing spaces.
    // Names may contain spaces ("Tmr Svc"), so fields are split on tabs only.
    // SOAR_PRINT drops a line when the print queue is full, and busy sensor tasks keep it
    // nearly full. This task has the lowest priority, so wait (up to 250 ms) for free slots
    // before each line instead of losing the table.
    void WaitForPrintRoom() {
        for (int i = 0; i < 250; i++) {
            if (CubeTask::Inst().GetEventQueue()->GetQueueMessageCount() + 3 < UART_TASK_QUEUE_DEPTH_OBJS) {
                return;
            }
            vTaskDelay(pdMS_TO_TICKS(1));
        }
    }

    char* ReadName(char* line, char* name, size_t size) {
        char* tab = strchr(line, '\t');
        if (tab == nullptr) {
            return nullptr;
        }
        size_t len = (size_t)(tab - line);
        while (len > 0 && line[len - 1] == ' ') {
            len--;
        }
        if (len >= size) {
            len = size - 1;
        }
        memcpy(name, line, len);
        name[len] = '\0';
        return tab + 1;
    }
}

/************************************
 * FUNCTION DEFINITIONS
 ************************************/
/**
 * @brief Constructor, sets all member variables
 */
ProfilerTask::ProfilerTask()
    : Task(TASK_PROFILER_QUEUE_DEPTH_OBJS) {}

/**
 * @brief Init task for RTOS
 */
void ProfilerTask::InitTask() {
  // Make sure the task is not already initialized
  SOAR_ASSERT(rtTaskHandle == nullptr, "Cannot initialize Profiler task twice");

  // Start the task
  BaseType_t rtValue = xTaskCreate(
      (TaskFunction_t)ProfilerTask::RunTask, (const char*)"ProfilerTask",
      (uint16_t)TASK_PROFILER_STACK_DEPTH_WORDS, (void*)this,
      (UBaseType_t)TASK_PROFILER_PRIORITY, (TaskHandle_t*)&rtTaskHandle);

  // Ensure creation succeded
  SOAR_ASSERT(rtValue == pdPASS, "ProfilerTask::InitTask - xTaskCreate() failed");
}


/**
 *    @brief Runcode for the ProfilerTask
 *           Also wakes every 2 s when not profiling, which keeps the run-time
 *           counter (RunTimeStatsTimer.c) read often enough to follow wrap-arounds.
 */
void ProfilerTask::Run(void* pvParams) {
  while (1) {
        // profile system while profileSystem is true
        if (profileSystem) {
            ProfileSystem();
        }
        vTaskDelay(pdMS_TO_TICKS(2000));    // delay interval
    }
}


size_t ProfilerTask::CollectTaskList(TaskProfile* list, size_t max) {
    // vTaskList line: "<name padded>\t<state char>\t<priority>\t<stack high water mark>\t<task number>\r\n"
    vTaskList(listBuffer);

    size_t count = 0;
    char* save = nullptr;
    for (char* line = strtok_r(listBuffer, "\r\n", &save); line != nullptr && count < max;
         line = strtok_r(nullptr, "\r\n", &save)) {
        TaskProfile& p = list[count];
        char* rest = ReadName(line, p.name, sizeof(p.name));
        char state = 0;
        unsigned int priority = 0, stack = 0, num = 0;
        if (rest == nullptr || sscanf(rest, "%c %u %u %u", &state, &priority, &stack, &num) != 4) {
            continue;
        }

        // convert state to human readable format
        const char* readableState;
        switch (state) {
            case 'X': readableState = "Executing"; break;
            case 'R': readableState = "Ready"; break;
            case 'B': readableState = "Blocked"; break;
            case 'S': readableState = "Suspended"; break;
            case 'D': readableState = "Deleted"; break;
            default:  readableState = "Unknown"; break;
        }
        strncpy(p.state, readableState, sizeof(p.state) - 1);
        p.state[sizeof(p.state) - 1] = '\0';
        p.priority = (int)priority;
        p.stackRemaining = (int)stack;
        strcpy(p.cpuPercent, "?");
        count++;
    }
    return count;
}


void ProfilerTask::CollectCPUStats(TaskProfile* list, size_t count) {
    // vTaskGetRunTimeStats line: "<name padded>\t<run time>\t\t<percent>%\r\n" (percent may be "<1")
    vTaskGetRunTimeStats(listBuffer);

    char* save = nullptr;
    for (char* line = strtok_r(listBuffer, "\r\n", &save); line != nullptr;
         line = strtok_r(nullptr, "\r\n", &save)) {
        char name[configMAX_TASK_NAME_LEN];
        char* rest = ReadName(line, name, sizeof(name));
        unsigned long runTime = 0;
        char percent[8] = "";
        if (rest == nullptr || sscanf(rest, "%lu %7s", &runTime, percent) != 2) {
            continue;
        }
        for (size_t i = 0; i < count; i++) {
            if (strcmp(list[i].name, name) == 0) {
                strncpy(list[i].cpuPercent, percent, sizeof(list[i].cpuPercent) - 1);
                list[i].cpuPercent[sizeof(list[i].cpuPercent) - 1] = '\0';
            }
        }
    }
}


void ProfilerTask::DisplayTable(TaskProfile* list, size_t count) {
    // print profile message for tasks
    WaitForPrintRoom();
    SOAR_PRINT("Task Name, Task State, Task Priority, Stack High Water Mark (words), Task CPU Usage\r\n\n");

    for (size_t i = 0; i < count; i++) {
        const TaskProfile& p = list[i];
        WaitForPrintRoom();
        SOAR_PRINT("%s, %s, %d, %d, %s\r\n", p.name, p.state, p.priority, p.stackRemaining, p.cpuPercent);
    }
}


void ProfilerTask::ProfileSystem() {
    if (uxTaskGetNumberOfTasks() > PROFILER_MAX_TASKS) {
        SOAR_PRINT("Profiler: more than %u tasks, raise PROFILER_MAX_TASKS\r\n", (unsigned)PROFILER_MAX_TASKS);
        return;
    }

    // clear terminal, previous task profiles
    WaitForPrintRoom();
    SOAR_PRINT("\033[2J\033[H");

    // collect profile stats, display profile stat table
    size_t count = CollectTaskList(profiles, PROFILER_MAX_TASKS);
    CollectCPUStats(profiles, count);
    DisplayTable(profiles, count);

    // display heap stats
    WaitForPrintRoom();
    SOAR_PRINT("\r\nFree Heap (bytes), Min Ever Free Heap (bytes)");
    WaitForPrintRoom();
    SOAR_PRINT("\r\n%lu, %lu\r\n", (unsigned long)xPortGetFreeHeapSize(), (unsigned long)xPortGetMinimumEverFreeHeapSize());
}
