cmake_minimum_required(VERSION 3.25)
project(OuroborosLiftedObjects LANGUAGES CXX)

set(OUROBOROS_NXRECOMP "" CACHE PATH "Pinned fefw-recomp/recomp directory")
set(OUROBOROS_LIFT_ROOT "" CACHE PATH "Directory containing <module>-lift subdirectories")
set(OUROBOROS_MODULES "rtld;main" CACHE STRING "Semicolon-separated module names")

if(NOT WIN32 OR NOT CMAKE_SIZEOF_VOID_P EQUAL 8
   OR NOT CMAKE_SYSTEM_PROCESSOR MATCHES "^(AMD64|amd64|x86_64|X86_64)$")
  message(FATAL_ERROR "This checkpoint requires a Windows x86-64 target")
endif()

if(NOT EXISTS "${OUROBOROS_NXRECOMP}/include/nxrecomp/cxx.h")
  message(FATAL_ERROR "Point OUROBOROS_NXRECOMP to a pinned fefw-recomp/recomp tree")
endif()

foreach(module IN LISTS OUROBOROS_MODULES)
  set(module_dir "${OUROBOROS_LIFT_ROOT}/${module}-lift")
  file(GLOB shards CONFIGURE_DEPENDS "${module_dir}/c_*.cpp")
  set(metadata "${module_dir}/module_${module}.cpp")
  if(NOT shards OR NOT EXISTS "${metadata}")
    message(FATAL_ERROR "Lift ${module} before compiling: ${module_dir}")
  endif()

  add_library(ouroboros_${module} OBJECT ${shards} "${metadata}")
  target_compile_features(ouroboros_${module} PRIVATE cxx_std_20)
  target_include_directories(ouroboros_${module} PRIVATE "${OUROBOROS_NXRECOMP}/include")
  if(MSVC)
    target_compile_options(ouroboros_${module} PRIVATE /Od)
  else()
    target_compile_options(ouroboros_${module} PRIVATE -O0 -mcx16 -ffp-contract=off -fno-strict-aliasing)
  endif()
endforeach()
