#include <gtest/gtest.h>

#include <vector>

#include "fleetscope/injectors.h"

namespace fleetscope {
namespace {

constexpr double kDt = 0.002;

// Feeds a ramp, so any repeated output is a held sample.
std::vector<double> RunRamp(FaultWindow w, std::uint64_t seed, int ticks) {
  EncoderDropoutInjector e(w, seed);
  std::vector<double> out;
  for (int i = 0; i < ticks; ++i) out.push_back(e.Apply(i * kDt, i, kDt));
  return out;
}

int Held(const std::vector<double>& v, int from, int to) {
  int n = 0;
  for (int i = from; i < to; ++i) n += v[i] != i;
  return n;
}

TEST(EncoderDropout, PassThroughWhenHealthy) {
  EXPECT_EQ(Held(RunRamp({}, 1, 5000), 0, 5000), 0);
}

TEST(EncoderDropout, HoldsOnlyInsideWindow) {
  const auto v = RunRamp({2.0, 6.0, 1.0}, 7, 5000);
  EXPECT_EQ(Held(v, 0, 1000), 0);
  EXPECT_GT(Held(v, 1000, 3000), 100);
  EXPECT_EQ(Held(v, 3000, 5000), 0);
}

TEST(EncoderDropout, HeldValueIsLastGoodReading) {
  const auto v = RunRamp({0.0, 10.0, 1.0}, 3, 5000);
  for (std::size_t i = 1; i < v.size(); ++i) {
    EXPECT_TRUE(v[i] == static_cast<double>(i) || v[i] == v[i - 1]);
  }
}

TEST(EncoderDropout, DeterministicPerSeed) {
  const FaultWindow w{0.0, 10.0, 0.8};
  EXPECT_EQ(RunRamp(w, 11, 5000), RunRamp(w, 11, 5000));
  EXPECT_NE(RunRamp(w, 11, 5000), RunRamp(w, 12, 5000));
}

}  // namespace
}  // namespace fleetscope
