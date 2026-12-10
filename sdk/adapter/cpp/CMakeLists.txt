# Copyright 2026 蜂元科技（郑州）有限责任公司
# SPDX-License-Identifier: Apache-2.0
cmake_minimum_required(VERSION 3.14)
project(simfactory_adapter_cpp LANGUAGES CXX)

set(CMAKE_CXX_STANDARD 17)
set(CMAKE_CXX_STANDARD_REQUIRED ON)
find_package(Threads REQUIRED)

# header-only SDK：别的工程 add_subdirectory 之后 target_link_libraries(xxx PRIVATE simfactory_adapter) 即可
add_library(simfactory_adapter INTERFACE)
target_include_directories(simfactory_adapter INTERFACE ${CMAKE_CURRENT_SOURCE_DIR})
target_link_libraries(simfactory_adapter INTERFACE Threads::Threads)
if(MSVC)
  target_compile_options(simfactory_adapter INTERFACE /utf-8)   # 源码里有中文字符串
endif()

add_executable(sim_feeder examples/sim_feeder.cpp)
target_link_libraries(sim_feeder PRIVATE simfactory_adapter)
if(MSVC)
  target_compile_options(sim_feeder PRIVATE /W4)
else()
  target_compile_options(sim_feeder PRIVATE -Wall)
endif()
