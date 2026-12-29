#include <array>
#include <numeric>
#include <span>

#include "gtest/gtest.h"
#include "nlohmann/json.hpp"
#include "sqlite3.h"

namespace simcore {
namespace {

TEST(DependencySmokeTest, CompilesWithCpp20) {
  constexpr std::array values{1, 2, 3};
  const std::span<const int> view(values);
  EXPECT_EQ(std::accumulate(view.begin(), view.end(), 0), 6);
}

TEST(DependencySmokeTest, ParsesJson) {
  const auto value = nlohmann::json::parse(R"({"tick":1})");
  EXPECT_EQ(value.at("tick").get<int>(), 1);
}

TEST(DependencySmokeTest, QueriesSqliteInMemory) {
  sqlite3* database = nullptr;
  const int open_result = sqlite3_open(":memory:", &database);
  EXPECT_EQ(open_result, SQLITE_OK);
  if (open_result == SQLITE_OK) {
    EXPECT_EQ(sqlite3_exec(database, "SELECT 1;", nullptr, nullptr, nullptr),
              SQLITE_OK);
  }
  EXPECT_EQ(sqlite3_close(database), SQLITE_OK);
}

}  // namespace
}  // namespace simcore
