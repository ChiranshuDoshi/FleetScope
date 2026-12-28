#include "fleetscope/c_api.h"

#include <gtest/gtest.h>

#include <string>

namespace {

const double kR[2] = {0.1, 0.1}, kRth[2] = {3, 3}, kC[2] = {5, 5}, kT0[2] = {25, 25};

fs_rig* Make(const fs_fault* faults, int n) {
  return fs_rig_create(2, kR, kRth, kC, 25.0, kT0, faults, n, 1);
}

TEST(CApi, FaultAffectsOnlyItsJoint) {
  const fs_fault f{FS_OVERHEAT, 1, 0.0, 10.0, 1.0};
  fs_rig* rig = Make(&f, 1);
  ASSERT_NE(rig, nullptr);
  double current[2] = {0, 0}, temp[2];
  for (int i = 0; i < 2000; ++i) fs_rig_thermal(rig, i * 0.002, 0.002, current, temp);
  EXPECT_DOUBLE_EQ(temp[0], 25.0);
  EXPECT_GT(temp[1], 30.0);
  fs_rig_destroy(rig);
}

TEST(CApi, InPlaceCallsAreSafe) {
  fs_rig* rig = Make(nullptr, 0);
  double v[2] = {1.5, -2.5};
  fs_rig_encoder(rig, 0.0, 0.002, v, v);
  fs_rig_feedback(rig, 0.0, v, v);
  EXPECT_DOUBLE_EQ(v[0], 1.5);
  EXPECT_DOUBLE_EQ(v[1], -2.5);
  fs_rig_destroy(rig);
}

TEST(CApi, ReportsInvalidInput) {
  const fs_fault bad_joint{FS_OVERHEAT, 2, 0, 1, 1};
  EXPECT_EQ(Make(&bad_joint, 1), nullptr);
  EXPECT_EQ(std::string(fs_last_error()), "joint out of range");
  const fs_fault twice[2] = {{FS_OVERHEAT, 0, 0, 1, 1}, {FS_OVERHEAT, 0, 2, 3, 1}};
  EXPECT_EQ(Make(twice, 2), nullptr);
}

}  // namespace
