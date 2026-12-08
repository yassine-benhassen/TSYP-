# Native build of the portable C code: protocol library (shared, for Python via ctypes)
# and the C unit tests of protocol/, firmware/sdm/lib/sdm_logic and firmware/car-ecu/lib/ecu_logic.
cmake_minimum_required(VERSION 3.16)
project(cabinguard C)

set(CMAKE_C_STANDARD 99)
set(CMAKE_C_STANDARD_REQUIRED ON)
add_compile_options(-Wall -Wextra -Werror)

find_library(MBEDCRYPTO mbedcrypto REQUIRED)

file(GLOB CG_PROTO_SRC ${CMAKE_SOURCE_DIR}/protocol/src/*.c)
add_library(cgproto SHARED ${CG_PROTO_SRC})
target_include_directories(cgproto PUBLIC ${CMAKE_SOURCE_DIR}/protocol/include)
target_link_libraries(cgproto PUBLIC ${MBEDCRYPTO})

file(GLOB ECU_LOGIC_SRC ${CMAKE_SOURCE_DIR}/firmware/car-ecu/lib/ecu_logic/*.c)
file(GLOB SDM_LOGIC_SRC ${CMAKE_SOURCE_DIR}/firmware/sdm/lib/sdm_logic/*.c)
file(GLOB TEST_SRC ${CMAKE_SOURCE_DIR}/tests/c/*.c)

add_executable(cg_tests ${TEST_SRC} ${ECU_LOGIC_SRC} ${SDM_LOGIC_SRC})
target_include_directories(cg_tests PRIVATE
    ${CMAKE_SOURCE_DIR}/tests/c
    ${CMAKE_SOURCE_DIR}/firmware/car-ecu/lib/ecu_logic
    ${CMAKE_SOURCE_DIR}/firmware/sdm/lib/sdm_logic)
target_link_libraries(cg_tests PRIVATE cgproto)

enable_testing()
add_test(NAME cg_tests COMMAND cg_tests)
