# soar-test on-target library.
#
# In SOAR's top-level CMakeLists.txt:
#
#   add_subdirectory(tools/soar-test/target)
#   add_executable(soar_test_fw ${FLIGHT_SOURCES_WITHOUT_MAIN} firmware/test/main_test.c
#                               firmware/test/sts_board.c)
#   target_link_libraries(soar_test_fw PRIVATE soar_test)
#   # + add target/sts_tests.ld snippet to the linker script
#
# The flight target never links soar_test -> zero test code in flight builds.

cmake_minimum_required(VERSION 3.16)

set(SOARTEST_SUITES "uart;flash;sensor;comms" CACHE STRING
    "Generic suites to compile (files target/suites/sts_<name>.c)")
set(SOARTEST_PORT "stm32_hal" CACHE STRING "Port file target/port/sts_port_<name>.c ('' = provide your own)")

add_library(soar_test STATIC
    ${CMAKE_CURRENT_LIST_DIR}/sts.c
    ${CMAKE_CURRENT_LIST_DIR}/sts_tables_weak.c
    ${CMAKE_CURRENT_LIST_DIR}/suites/sts_drivers_weak.c)

foreach(s IN LISTS SOARTEST_SUITES)
    target_sources(soar_test PRIVATE ${CMAKE_CURRENT_LIST_DIR}/suites/sts_${s}.c)
endforeach()

if(SOARTEST_PORT)
    target_sources(soar_test PRIVATE ${CMAKE_CURRENT_LIST_DIR}/port/sts_port_${SOARTEST_PORT}.c)
endif()

target_include_directories(soar_test PUBLIC
    ${CMAKE_CURRENT_LIST_DIR}
    ${CMAKE_CURRENT_LIST_DIR}/suites)

# Descriptors live in a static library: force the linker to pull every object
# so STS_TEST() entries are never dropped.
target_link_options(soar_test INTERFACE
    "LINKER:--whole-archive" "$<TARGET_FILE:soar_test>" "LINKER:--no-whole-archive")

# soar_test needs the HAL/FreeRTOS include paths of the firmware target:
#   target_link_libraries(soar_test PRIVATE <your hal/freertos interface lib>)
