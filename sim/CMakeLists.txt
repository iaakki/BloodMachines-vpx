cmake_minimum_required(VERSION 3.25)
project(bmsim LANGUAGES C CXX)

# Same VBScript engine VPX Standalone uses (Wine's vbscript as a library).
include(FetchContent)
set(PLATFORM linux CACHE STRING "")
set(ARCH x64 CACHE STRING "")
set(BUILD_SHARED ON CACHE BOOL "")
set(BUILD_STATIC OFF CACHE BOOL "")
FetchContent_Declare(libwinevbs
  GIT_REPOSITORY https://github.com/vpinball/libwinevbs.git
  GIT_TAG 47d6341ecb9e6e78ee0a8bdfa22b253a111a4345)
# The project uses CMAKE_SOURCE_DIR, so it has to be built as its own project.
FetchContent_GetProperties(libwinevbs)
if(NOT libwinevbs_POPULATED)
  if(POLICY CMP0169)
    cmake_policy(SET CMP0169 OLD)
  endif()
  FetchContent_Populate(libwinevbs)
endif()
set(W ${libwinevbs_SOURCE_DIR})
set(WB ${CMAKE_BINARY_DIR}/winevbs)
include(ExternalProject)
ExternalProject_Add(winevbs_build
  SOURCE_DIR ${W} BINARY_DIR ${WB}
  CMAKE_ARGS -DCMAKE_BUILD_TYPE=Release -DPLATFORM=${PLATFORM} -DARCH=${ARCH} -DBUILD_STATIC=OFF
  BUILD_BYPRODUCTS ${WB}/libwinevbs.so
  INSTALL_COMMAND "")

set(CORE_VBS ${CMAKE_BINARY_DIR}/core.vbs)
if(NOT EXISTS ${CORE_VBS})
  file(DOWNLOAD
    https://raw.githubusercontent.com/vpinball/vpinball/v10.8.0-2051-28dd6c3/scripts/core.vbs
    ${CORE_VBS} STATUS st)
  list(GET st 0 rc)
  if(NOT rc EQUAL 0)
    file(REMOVE ${CORE_VBS})
    message(FATAL_ERROR "core.vbs download failed: ${st}")
  endif()
endif()

add_executable(bmsim host.cpp)
add_dependencies(bmsim winevbs_build)
target_compile_features(bmsim PRIVATE cxx_std_17)
target_compile_options(bmsim PRIVATE -DWIN32_LEAN_AND_MEAN -DWINE_UNICODE_NATIVE -D__LIBWINEVBS__ -D__WINESRC__ -O2 -g -Wall -Wno-unknown-pragmas -Wno-attributes -Wno-non-virtual-dtor -Wno-ignored-attributes)
target_include_directories(bmsim SYSTEM PRIVATE ${W}/include ${W}/wine/include)
target_link_libraries(bmsim PRIVATE ${WB}/libwinevbs.so)
set_target_properties(bmsim PROPERTIES BUILD_RPATH ${WB})
