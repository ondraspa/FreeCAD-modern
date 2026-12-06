// SPDX-License-Identifier: LGPL-2.1-or-later

#include <cmath>
#include <numbers>

#include <gtest/gtest.h>

#include <Mod/Part/App/Geometry.h>
#include <Mod/Sketcher/App/GeometryFacade.h>
#include <Mod/Sketcher/App/SketchObject.h>
#include <Mod/Sketcher/Gui/ClosedContourBuilder.h>

#include "../App/SketcherTestHelpers.h"

namespace
{

double triangulatedArea(const SketcherGui::ClosedContourRegion& region)
{
    double sum = 0.0;
    for (const auto& tri : region.triangles) {
        const auto& a = region.polygon[static_cast<std::size_t>(tri[0])];
        const auto& b = region.polygon[static_cast<std::size_t>(tri[1])];
        const auto& c = region.polygon[static_cast<std::size_t>(tri[2])];
        sum += 0.5 * std::abs((b.x - a.x) * (c.y - a.y) - (b.y - a.y) * (c.x - a.x));
    }
    return sum;
}

void addRect(SketcherGui::ContourSceneInput& input, double x0, double y0, double x1, double y1)
{
    input.lines.push_back({{x0, y0}, {x1, y0}});
    input.lines.push_back({{x1, y0}, {x1, y1}});
    input.lines.push_back({{x1, y1}, {x0, y1}});
    input.lines.push_back({{x0, y1}, {x0, y0}});
}

}  // namespace

TEST(ClosedContourBuilderTest, SingleClosedRectangle)
{
    SketcherGui::ContourSceneInput input;
    addRect(input, 0.0, 0.0, 60.0, 40.0);

    const auto regions = SketcherGui::ClosedContourBuilder::build(input);
    ASSERT_EQ(regions.size(), 1u);
    EXPECT_NEAR(regions[0].area, 2400.0, 1e-3);
    EXPECT_NEAR(triangulatedArea(regions[0]), 2400.0, 1e-3);
    EXPECT_EQ(regions[0].nestingDepth, 0);
}

TEST(ClosedContourBuilderTest, OpenShapeProducesZeroContours)
{
    SketcherGui::ContourSceneInput input;
    input.lines.push_back({{0.0, 0.0}, {50.0, 0.0}});
    input.lines.push_back({{50.0, 0.0}, {50.0, 30.0}});
    input.lines.push_back({{50.0, 30.0}, {10.0, 30.0}});

    const auto regions = SketcherGui::ClosedContourBuilder::build(input);
    EXPECT_TRUE(regions.empty());
}

TEST(ClosedContourBuilderTest, DanglingOverhangPrunedCleanly)
{
    SketcherGui::ContourSceneInput input;
    addRect(input, 0.0, 0.0, 40.0, 30.0);
    // Add an overhanging open tail extending from the right edge
    input.lines.push_back({{40.0, 15.0}, {75.0, 15.0}});

    const auto regions = SketcherGui::ClosedContourBuilder::build(input);
    ASSERT_EQ(regions.size(), 1u);
    EXPECT_NEAR(regions[0].area, 1200.0, 1e-2);
    EXPECT_EQ(regions[0].nestingDepth, 0);
}

TEST(ClosedContourBuilderTest, NestedCircleHasHigherNestingDepth)
{
    SketcherGui::ContourSceneInput input;
    addRect(input, -50.0, -30.0, 50.0, 30.0);
    input.circles.push_back({{0.0, 0.0}, 12.0});

    const auto regions = SketcherGui::ClosedContourBuilder::build(input);
    ASSERT_EQ(regions.size(), 2u);

    int outerCount = 0;
    int innerCount = 0;
    for (const auto& r : regions) {
        if (r.nestingDepth == 0) {
            ++outerCount;
            EXPECT_NEAR(r.area, 6000.0, 1.0);
        }
        else if (r.nestingDepth == 1) {
            ++innerCount;
            EXPECT_NEAR(r.area, std::numbers::pi * 144.0, 4.0);
        }
    }
    EXPECT_EQ(outerCount, 1);
    EXPECT_EQ(innerCount, 1);
}

TEST(ClosedContourBuilderTest, TJunctionSplitsRectangleIntoTwoRegions)
{
    SketcherGui::ContourSceneInput input;
    addRect(input, 0.0, 0.0, 80.0, 40.0);
    // Vertical divider creating two T-junctions on the top and bottom edges
    input.lines.push_back({{40.0, 0.0}, {40.0, 40.0}});

    const auto regions = SketcherGui::ClosedContourBuilder::build(input);
    ASSERT_EQ(regions.size(), 2u);
    EXPECT_NEAR(regions[0].area, 1600.0, 1e-2);
    EXPECT_NEAR(regions[1].area, 1600.0, 1e-2);
    EXPECT_EQ(regions[0].nestingDepth, 0);
    EXPECT_EQ(regions[1].nestingDepth, 0);
}

TEST(ClosedContourBuilderTest, ConcaveLShapeTriangulatesExactArea)
{
    SketcherGui::ContourSceneInput input;
    input.lines.push_back({{0.0, 0.0}, {60.0, 0.0}});
    input.lines.push_back({{60.0, 0.0}, {60.0, 20.0}});
    input.lines.push_back({{60.0, 20.0}, {20.0, 20.0}});
    input.lines.push_back({{20.0, 20.0}, {20.0, 60.0}});
    input.lines.push_back({{20.0, 60.0}, {0.0, 60.0}});
    input.lines.push_back({{0.0, 60.0}, {0.0, 0.0}});

    const auto regions = SketcherGui::ClosedContourBuilder::build(input);
    ASSERT_EQ(regions.size(), 1u);
    const double expectedArea = 60.0 * 60.0 - 40.0 * 40.0;  // 2000
    EXPECT_NEAR(regions[0].area, expectedArea, 1e-2);
    EXPECT_NEAR(triangulatedArea(regions[0]), expectedArea, 1e-2);
}

TEST(ClosedContourBuilderTest, CircleCrossedByLineSplitsIntoTwoSubContours)
{
    SketcherGui::ContourSceneInput input;
    input.circles.push_back({{0.0, 0.0}, 20.0});
    input.lines.push_back({{-30.0, 0.0}, {30.0, 0.0}});

    const auto regions = SketcherGui::ClosedContourBuilder::build(input);
    ASSERT_EQ(regions.size(), 2u);
    const double halfCircleArea = 0.5 * std::numbers::pi * 400.0;
    EXPECT_NEAR(regions[0].area, halfCircleArea, 4.0);
    EXPECT_NEAR(regions[1].area, halfCircleArea, 4.0);
}

TEST_F(SketchObjectTest, TrimToConstructionOneCutLine)
{
    auto* sketch = getObject();
    auto addLine = [sketch](double x1, double y1, double x2, double y2) {
        Part::GeomLineSegment seg;
        seg.setPoints(Base::Vector3d(x1, y1, 0.0), Base::Vector3d(x2, y2, 0.0));
        return sketch->addGeometry(&seg, false);
    };

    const int targetId = addLine(0.0, 0.0, 100.0, 0.0);
    addLine(60.0, -20.0, 60.0, 20.0);

    // Trim the right overhang (x > 60) into construction geometry
    ASSERT_EQ(
        sketch->trim(targetId, Base::Vector3d(85.0, 0.0, 0.0), false, /*toConstruction=*/true),
        Sketcher::SketchSolveStatus::Success
    );

    EXPECT_EQ(sketch->getHighestCurveIndex() + 1, 3);
    EXPECT_FALSE(Sketcher::GeometryFacade::getConstruction(sketch->getGeometry(targetId)));
    EXPECT_TRUE(Sketcher::GeometryFacade::getConstruction(sketch->getGeometry(2)));

    const auto* keptLine = dynamic_cast<const Part::GeomLineSegment*>(sketch->getGeometry(targetId));
    const auto* constLine = dynamic_cast<const Part::GeomLineSegment*>(sketch->getGeometry(2));
    ASSERT_NE(keptLine, nullptr);
    ASSERT_NE(constLine, nullptr);

    EXPECT_NEAR(keptLine->getStartPoint().x, 0.0, 1e-3);
    EXPECT_NEAR(keptLine->getEndPoint().x, 60.0, 1e-3);
    EXPECT_NEAR(constLine->getStartPoint().x, 60.0, 1e-3);
    EXPECT_NEAR(constLine->getEndPoint().x, 100.0, 1e-3);

    EXPECT_EQ(sketch->solve(), Sketcher::SketchSolveStatus::Success);
    EXPECT_FALSE(sketch->getLastHasRedundancies());
    EXPECT_FALSE(sketch->getLastHasPartialRedundancies());
    EXPECT_FALSE(sketch->getLastHasConflicts());

    // Calling trim(..., toConstruction=true) on the construction tail is idempotent
    ASSERT_EQ(
        sketch->trim(2, Base::Vector3d(85.0, 0.0, 0.0), false, /*toConstruction=*/true),
        Sketcher::SketchSolveStatus::Success
    );
    EXPECT_EQ(sketch->getHighestCurveIndex() + 1, 3);
    EXPECT_TRUE(Sketcher::GeometryFacade::getConstruction(sketch->getGeometry(2)));
}

TEST_F(SketchObjectTest, TrimToConstructionHorizontalLineZeroPartialRedundancy)
{
    auto* sketch = getObject();
    auto addLine = [sketch](double x1, double y1, double x2, double y2) {
        Part::GeomLineSegment seg;
        seg.setPoints(Base::Vector3d(x1, y1, 0.0), Base::Vector3d(x2, y2, 0.0));
        return sketch->addGeometry(&seg, false);
    };

    const int targetId = addLine(0.0, 8.0, 74.0, 8.0);
    addLine(45.0, -20.0, 45.0, 20.0);
    auto horiz = std::make_unique<Sketcher::Constraint>();
    horiz->Type = Sketcher::Horizontal;
    horiz->First = targetId;
    sketch->addConstraint(std::move(horiz));

    ASSERT_EQ(
        sketch->trim(targetId, Base::Vector3d(62.0, 8.0, 0.0), false, /*toConstruction=*/true),
        Sketcher::SketchSolveStatus::Success
    );
    EXPECT_EQ(sketch->solve(), Sketcher::SketchSolveStatus::Success);
    EXPECT_FALSE(sketch->getLastHasRedundancies());
    EXPECT_FALSE(sketch->getLastHasPartialRedundancies());
    EXPECT_FALSE(sketch->getLastHasConflicts());
}

TEST_F(SketchObjectTest, TrimToConstructionTwoCutLine)
{
    auto* sketch = getObject();
    auto addLine = [sketch](double x1, double y1, double x2, double y2) {
        Part::GeomLineSegment seg;
        seg.setPoints(Base::Vector3d(x1, y1, 0.0), Base::Vector3d(x2, y2, 0.0));
        return sketch->addGeometry(&seg, false);
    };

    const int targetId = addLine(0.0, 0.0, 100.0, 0.0);
    addLine(30.0, -20.0, 30.0, 20.0);
    addLine(70.0, -20.0, 70.0, 20.0);

    // Trim the middle section (30 < x < 70) into construction geometry
    ASSERT_EQ(
        sketch->trim(targetId, Base::Vector3d(50.0, 0.0, 0.0), false, /*toConstruction=*/true),
        Sketcher::SketchSolveStatus::Success
    );

    // Original split into 2 solid outer segments + 2 cutting lines + 1 construction middle = 5
    EXPECT_EQ(sketch->getHighestCurveIndex() + 1, 5);
    int constructionCount = 0;
    for (int i = 0; i <= sketch->getHighestCurveIndex(); ++i) {
        if (Sketcher::GeometryFacade::getConstruction(sketch->getGeometry(i))) {
            ++constructionCount;
            const auto* seg = dynamic_cast<const Part::GeomLineSegment*>(sketch->getGeometry(i));
            ASSERT_NE(seg, nullptr);
            EXPECT_NEAR(seg->getStartPoint().x, 30.0, 1e-3);
            EXPECT_NEAR(seg->getEndPoint().x, 70.0, 1e-3);
        }
    }
    EXPECT_EQ(constructionCount, 1);
    EXPECT_EQ(sketch->solve(), Sketcher::SketchSolveStatus::Success);
    EXPECT_FALSE(sketch->getLastHasRedundancies());
    EXPECT_FALSE(sketch->getLastHasPartialRedundancies());
    EXPECT_FALSE(sketch->getLastHasConflicts());
}

TEST_F(SketchObjectTest, TrimToConstructionClosedCircleDiameterCut)
{
    auto* sketch = getObject();
    Part::GeomCircle circle;
    circle.setCenter(Base::Vector3d(0.0, 0.0, 0.0));
    circle.setRadius(25.0);
    const int circleId = sketch->addGeometry(&circle, false);

    Part::GeomLineSegment cutLine;
    cutLine.setPoints(Base::Vector3d(-40.0, 0.0, 0.0), Base::Vector3d(40.0, 0.0, 0.0));
    sketch->addGeometry(&cutLine, false);

    // Trim the lower semicircle (y < 0) to construction
    ASSERT_EQ(
        sketch->trim(circleId, Base::Vector3d(0.0, -25.0, 0.0), false, /*toConstruction=*/true),
        Sketcher::SketchSolveStatus::Success
    );

    EXPECT_EQ(sketch->getHighestCurveIndex() + 1, 3);
    EXPECT_FALSE(Sketcher::GeometryFacade::getConstruction(sketch->getGeometry(circleId)));
    EXPECT_TRUE(Sketcher::GeometryFacade::getConstruction(sketch->getGeometry(2)));

    const auto* keptArc = dynamic_cast<const Part::GeomArcOfCircle*>(sketch->getGeometry(circleId));
    const auto* constArc = dynamic_cast<const Part::GeomArcOfCircle*>(sketch->getGeometry(2));
    ASSERT_NE(keptArc, nullptr);
    ASSERT_NE(constArc, nullptr);
    EXPECT_NEAR(keptArc->getRadius(), 25.0, 1e-3);
    EXPECT_NEAR(constArc->getRadius(), 25.0, 1e-3);

    EXPECT_EQ(sketch->solve(), Sketcher::SketchSolveStatus::Success);
    EXPECT_FALSE(sketch->getLastHasRedundancies());
    EXPECT_FALSE(sketch->getLastHasPartialRedundancies());
    EXPECT_FALSE(sketch->getLastHasConflicts());
}

TEST_F(SketchObjectTest, TrimToConstructionUncutCurveConvertsWholeCurve)
{
    auto* sketch = getObject();
    Part::GeomLineSegment seg;
    seg.setPoints(Base::Vector3d(0.0, 0.0, 0.0), Base::Vector3d(40.0, 0.0, 0.0));
    const int lineId = sketch->addGeometry(&seg, false);

    ASSERT_EQ(
        sketch->trim(lineId, Base::Vector3d(20.0, 0.0, 0.0), false, /*toConstruction=*/true),
        Sketcher::SketchSolveStatus::Success
    );
    EXPECT_EQ(sketch->getHighestCurveIndex() + 1, 1);
    EXPECT_TRUE(Sketcher::GeometryFacade::getConstruction(sketch->getGeometry(lineId)));
}

TEST(ClosedContourTest, TopologyDiagnosticsCleanClosedSquare)
{
    SketcherGui::ContourSceneInput input;
    input.lines.push_back({{0.0, 0.0}, {40.0, 0.0}});
    input.lines.push_back({{40.0, 0.0}, {40.0, 30.0}});
    input.lines.push_back({{40.0, 30.0}, {0.0, 30.0}});
    input.lines.push_back({{0.0, 30.0}, {0.0, 0.0}});

    const auto diag = SketcherGui::ClosedContourBuilder::analyzeTopology(input, 1.5);
    EXPECT_TRUE(diag.openEndpoints.empty());
    EXPECT_TRUE(diag.tJunctions.empty());
    EXPECT_TRUE(diag.closeableGaps.empty());
}

TEST(ClosedContourTest, TopologyDiagnosticsDetectsOpenCornerGapAndAutoFixPair)
{
    SketcherGui::ContourSceneInput input;
    input.lines.push_back({{0.0, 0.0}, {40.0, 0.0}});
    input.lines.push_back({{40.0, 0.0}, {40.0, 30.0}});
    input.lines.push_back({{40.0, 30.0}, {0.0, 30.0}});
    // Leave a 0.45 mm open gap near (0, 0)
    input.lines.push_back({{0.0, 30.0}, {0.0, 0.45}});

    const auto diag = SketcherGui::ClosedContourBuilder::analyzeTopology(input, 1.5);
    EXPECT_EQ(diag.openEndpoints.size(), std::size_t {2});
    EXPECT_TRUE(diag.tJunctions.empty());
    ASSERT_EQ(diag.closeableGaps.size(), std::size_t {1});
    EXPECT_NEAR(diag.closeableGaps[0].distance, 0.45, 1e-3);
}

TEST(ClosedContourTest, TopologyDiagnosticsDetectsTJunctionsAndDanglingSpur)
{
    SketcherGui::ContourSceneInput input;
    // Closed 40x30 rectangle with an interior crossbar creating 2 T-junctions
    input.lines.push_back({{0.0, 0.0}, {40.0, 0.0}});
    input.lines.push_back({{40.0, 0.0}, {40.0, 30.0}});
    input.lines.push_back({{40.0, 30.0}, {0.0, 30.0}});
    input.lines.push_back({{0.0, 30.0}, {0.0, 0.0}});
    input.lines.push_back({{20.0, 0.0}, {20.0, 30.0}});
    // Plus a dangling spur off the right edge -> 1 open endpoint + 1 extra T-junction
    input.lines.push_back({{40.0, 15.0}, {55.0, 15.0}});

    const auto diag = SketcherGui::ClosedContourBuilder::analyzeTopology(input, 1.5);
    EXPECT_EQ(diag.openEndpoints.size(), std::size_t {1});
    EXPECT_EQ(diag.tJunctions.size(), std::size_t {3});
    EXPECT_TRUE(diag.closeableGaps.empty());
}

