cmake_minimum_required(VERSION 3.25)
project(SimCore VERSION 0.1.0 LANGUAGES CXX)

set(CMAKE_CXX_EXTENSIONS OFF)
include(CTest)
option(SIMCORE_ENABLE_CLANG_TIDY "Run clang-tidy during compilation" OFF)

if(SIMCORE_ENABLE_CLANG_TIDY)
  find_program(CLANG_TIDY_EXECUTABLE NAMES clang-tidy REQUIRED)
  set(CMAKE_CXX_CLANG_TIDY "${CLANG_TIDY_EXECUTABLE};--warnings-as-errors=*")
endif()

if(BUILD_TESTING)
  find_package(GTest CONFIG REQUIRED)
  find_package(nlohmann_json CONFIG REQUIRED)
  find_package(SQLite3 REQUIRED)

  add_executable(simcore_dependency_smoke_test tests/dependency_smoke_test.cc)
  target_compile_features(simcore_dependency_smoke_test PRIVATE cxx_std_20)
  target_link_libraries(simcore_dependency_smoke_test PRIVATE
    GTest::gtest_main nlohmann_json::nlohmann_json SQLite::SQLite3)

  include(GoogleTest)
  gtest_discover_tests(simcore_dependency_smoke_test)
endif()
