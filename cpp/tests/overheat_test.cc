#include <gtest/gtest.h>

#include <stdexcept>

#include "fleetscope/injectors.h"

namespace fleetscope {
namespace {

constexpr double kDt = 0.002;

double RunFor(MotorOverheatInjector& m, double seconds, double current) {
  const int ticks = static_cast<int>(seconds / kDt);
  for (int i = 0; i < ticks; ++i) m.Step(i * kDt, current, kDt);
  return m.temperature_c();
}

TEST(Overheat, HealthyMotorSettlesAtAnalyticSteadyState) {
  MotorOverheatInjector m({0.1, 3.0, 5.0, 25.0}, 25.0, {});
  // i^2 R Rth = 100 * 0.1 * 3 = 30 K above ambient; 150 s is ten time constants.
  EXPECT_NEAR(RunFor(m, 150.0, 10.0), 55.0, 0.01);
}

TEST(Overheat, IdleMotorStaysAtAmbient) {
  MotorOverheatInjector m({}, 25.0, {});
  EXPECT_DOUBLE_EQ(RunFor(m, 5.0, 0.0), 25.0);
}

TEST(Overheat, NoEffectBeforeWindowOpens) {
  MotorOverheatInjector healthy({}, 25.0, {});
  MotorOverheatInjector faulty({}, 25.0, {5.0, 10.0, 1.0});
  EXPECT_DOUBLE_EQ(RunFor(healthy, 5.0, 5.0), RunFor(faulty, 5.0, 5.0));
}

TEST(Overheat, HotterWithSeverity) {
  double previous = 0.0;
  for (double severity : {0.0, 0.3, 0.6, 1.0}) {
    MotorOverheatInjector m({}, 25.0, {1.0, 20.0, severity});
    const double t = RunFor(m, 15.0, 5.0);
    EXPECT_GT(t, previous);
    previous = t;
  }
}

TEST(Overheat, RejectsBadInput) {
  EXPECT_THROW(MotorOverheatInjector({0.0, 3.0, 5.0, 25.0}, 25.0, {}), std::invalid_argument);
  EXPECT_THROW(MotorOverheatInjector({}, 25.0, {0.0, 1.0, 1.5}), std::invalid_argument);
  EXPECT_THROW(MotorOverheatInjector({}, 25.0, {2.0, 1.0, 0.5}), std::invalid_argument);
}

}  // namespace
}  // namespace fleetscope
