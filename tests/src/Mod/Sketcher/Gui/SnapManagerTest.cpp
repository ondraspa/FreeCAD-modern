// SPDX-License-Identifier: LGPL-2.1-or-later

#include <gtest/gtest.h>

#include <Mod/Sketcher/Gui/MagneticSnapEngine.h>

using namespace SketcherGui;
using namespace Sketcher;

namespace
{

SnapSceneSnapshot makeDemoScene(double scale = 10.0)
{
    SnapSceneSnapshot scene;
    scene.scaleFactor = scale;
    // Horizontal base edge (geo 0): (10, 20) -> (50, 20)
    scene.lines.push_back(SnapLineSegment {
        .geoId = 0,
        .start = Base::Vector2d(10.0, 20.0),
        .end = Base::Vector2d(50.0, 20.0),
    });
    // Vertical wall edge (geo 1): (50, 20) -> (50, 60)
    scene.lines.push_back(SnapLineSegment {
        .geoId = 1,
        .start = Base::Vector2d(50.0, 20.0),
        .end = Base::Vector2d(50.0, 60.0),
    });
    // Circle (geo 2): center (80, 40), radius 15
    scene.circles.push_back(SnapCircle {
        .geoId = 2,
        .center = Base::Vector2d(80.0, 40.0),
        .radius = 15.0,
        .isArc = false,
    });
    return scene;
}

}  // namespace

TEST(SnapManagerMagneticTest, endpointCaptureAndStickyHysteresis)
{
    const auto scene = makeDemoScene(10.0);  // pointCapture=2.8, pointRelease=4.4
    StickySnapState sticky;

    // 1. Approach within capture radius (2.2 units from (10, 20)) -> locks magnetically
    const auto r1 = MagneticSnapEngine::compute(
        Base::Vector2d(12.2, 20.0),
        SnapType::All,
        scene,
        sticky
    );
    EXPECT_EQ(r1.kind, SnapKind::Endpoint);
    EXPECT_EQ(r1.geoId, 0);
    EXPECT_EQ(r1.posId, PointPos::start);
    EXPECT_NEAR(r1.position.x, 10.0, 1e-6);
    EXPECT_NEAR(r1.position.y, 20.0, 1e-6);
    EXPECT_TRUE(r1.markerPos.has_value());

    // 2. Cursor jitters outside capture radius (3.8 > 2.8) but inside release radius (4.4) -> STAYS LOCKED
    const auto r2 = MagneticSnapEngine::compute(
        Base::Vector2d(13.8, 20.2),
        SnapType::All,
        scene,
        sticky
    );
    EXPECT_EQ(r2.kind, SnapKind::Endpoint);
    EXPECT_EQ(r2.geoId, 0);
    EXPECT_NEAR(r2.position.x, 10.0, 1e-6);
    EXPECT_NEAR(r2.position.y, 20.0, 1e-6);

    // 3. Pull well past release radius (5.0 > 4.4) -> releases cleanly
    const auto r3 = MagneticSnapEngine::compute(
        Base::Vector2d(15.0, 25.5),
        SnapType::All,
        scene,
        sticky
    );
    EXPECT_NE(r3.kind, SnapKind::Endpoint);
}

TEST(SnapManagerMagneticTest, offLineMidpointAndCircleQuadrantAndIntersection)
{
    auto scene = makeDemoScene(10.0);
    // Add vertical crossing line through geo 0 at (26, 20) (midpoint of geo 3 is (26, 25), distinct from crossing)
    scene.lines.push_back(SnapLineSegment {
        .geoId = 3,
        .start = Base::Vector2d(26.0, 5.0),
        .end = Base::Vector2d(26.0, 45.0),
    });
    // Add horizontal crossing line through circle geo 2 (center (80, 40), R=15) at y=49:
    // sqrt(15^2 - 9^2) = 12 -> exact non-quadrant crossings at (68, 49) and (92, 49), midpoint at (82, 49)
    scene.lines.push_back(SnapLineSegment {
        .geoId = 4,
        .start = Base::Vector2d(54.0, 49.0),
        .end = Base::Vector2d(110.0, 49.0),
    });

    // 1. Midpoint of geo 0 is (30, 20): approach laterally from 2.0 units off the line -> snaps directly to midpoint
    StickySnapState sticky;
    const auto rMid = MagneticSnapEngine::compute(
        Base::Vector2d(30.3, 22.0),
        SnapType::All,
        scene,
        sticky
    );
    EXPECT_EQ(rMid.kind, SnapKind::Midpoint);
    EXPECT_EQ(rMid.geoId, 0);
    EXPECT_NEAR(rMid.position.x, 30.0, 1e-6);
    EXPECT_NEAR(rMid.position.y, 20.0, 1e-6);

    // 2. Circle quadrant top of geo 2 is (80, 55)
    sticky.reset();
    const auto rQuad = MagneticSnapEngine::compute(
        Base::Vector2d(80.8, 56.8),
        SnapType::All,
        scene,
        sticky
    );
    EXPECT_EQ(rQuad.kind, SnapKind::Quadrant);
    EXPECT_EQ(rQuad.geoId, 2);
    EXPECT_NEAR(rQuad.position.x, 80.0, 1e-6);
    EXPECT_NEAR(rQuad.position.y, 55.0, 1e-6);

    // 3. Interior crossing intersection of geo 0 & geo 3 is (26, 20)
    sticky.reset();
    const auto rIx = MagneticSnapEngine::compute(
        Base::Vector2d(25.2, 21.3),
        SnapType::All,
        scene,
        sticky
    );
    EXPECT_EQ(rIx.kind, SnapKind::Intersection);
    EXPECT_NEAR(rIx.position.x, 26.0, 1e-6);
    EXPECT_NEAR(rIx.position.y, 20.0, 1e-6);

    // 4. Line-circle crossing intersection of geo 4 & geo 2 is (68, 49)
    sticky.reset();
    const auto rCircIx = MagneticSnapEngine::compute(
        Base::Vector2d(67.2, 50.1),
        SnapType::All,
        scene,
        sticky
    );
    EXPECT_EQ(rCircIx.kind, SnapKind::Intersection);
    EXPECT_NEAR(rCircIx.position.x, 68.0, 1e-6);
    EXPECT_NEAR(rCircIx.position.y, 49.0, 1e-6);
}

TEST(SnapManagerMagneticTest, curveWithHorizontalSegmentStartGuideIntersection)
{
    auto scene = makeDemoScene(10.0);
    // Drawing a line from (15, 42) horizontally toward vertical edge geo 1 (x = 50, y in [20, 60])
    scene.activeSegmentStart = Base::Vector2d(15.0, 42.0);
    StickySnapState sticky;

    const auto r = MagneticSnapEngine::compute(
        Base::Vector2d(48.6, 43.0),
        SnapType::All,
        scene,
        sticky
    );
    EXPECT_EQ(r.kind, SnapKind::Edge);
    EXPECT_EQ(r.geoId, 1);
    EXPECT_NEAR(r.position.x, 50.0, 1e-6);
    EXPECT_NEAR(r.position.y, 42.0, 1e-6);
    EXPECT_GE(r.guideSegments.size(), 2U);
}

TEST(SnapManagerMagneticTest, dualAxisAlignmentTrackingAndShortSegmentGuard)
{
    auto scene = makeDemoScene(10.0);
    StickySnapState sticky;

    // Near virtual intersection of geo 0 start X=10 and geo 1 end Y=60 -> locks BOTH axes with 2 guide lines!
    const auto rDual = MagneticSnapEngine::compute(
        Base::Vector2d(11.4, 58.7),
        SnapType::All,
        scene,
        sticky
    );
    EXPECT_EQ(rDual.kind, SnapKind::Alignment);
    EXPECT_TRUE(rDual.snappedX);
    EXPECT_TRUE(rDual.snappedY);
    EXPECT_NEAR(rDual.position.x, 10.0, 1e-6);
    EXPECT_NEAR(rDual.position.y, 60.0, 1e-6);
    EXPECT_EQ(rDual.guideSegments.size(), 4U);  // 2 dashed guide segments (X + Y)
    EXPECT_TRUE(rDual.markerPos.has_value());

    // Sticky corridor: move 2.9 units off X=10 (< alignRelease 3.3) -> stays locked to X=10!
    const auto rSticky = MagneticSnapEngine::compute(
        Base::Vector2d(12.9, 75.0),
        SnapType::All,
        scene,
        sticky
    );
    EXPECT_EQ(rSticky.kind, SnapKind::Alignment);
    EXPECT_TRUE(rSticky.snappedX);
    EXPECT_NEAR(rSticky.position.x, 10.0, 1e-6);

    // Short-segment guard: drawing diagonally away from activeSegmentStart at 45 deg must NOT collapse onto start!
    sticky.reset();
    scene.activeSegmentStart = Base::Vector2d(100.0, 100.0);
    const auto rDiag = MagneticSnapEngine::compute(
        Base::Vector2d(101.9, 101.9),
        SnapType::All,
        scene,
        sticky
    );
    EXPECT_GT((rDiag.position - *scene.activeSegmentStart).Length(), 1.0);
}

TEST(SnapManagerMagneticTest, dragSelfExclusionPreventsSelfSnap)
{
    auto scene = makeDemoScene(10.0);
    // Dragging endpoint (geo 0, start) at (10, 20) — must ignore self and snap cleanly to Origin when near (0, 0)
    scene.excludedDragged.push_back(GeoElementId(0, PointPos::start));
    StickySnapState sticky;

    const auto rNearSelf = MagneticSnapEngine::compute(
        Base::Vector2d(10.5, 20.5),
        SnapType::All,
        scene,
        sticky
    );
    EXPECT_FALSE(rNearSelf.kind == SnapKind::Endpoint && rNearSelf.geoId == 0
                 && rNearSelf.posId == PointPos::start);

    const auto rNearOrigin = MagneticSnapEngine::compute(
        Base::Vector2d(1.5, -1.2),
        SnapType::All,
        scene,
        sticky
    );
    EXPECT_EQ(rNearOrigin.kind, SnapKind::Origin);
    EXPECT_NEAR(rNearOrigin.position.x, 0.0, 1e-6);
    EXPECT_NEAR(rNearOrigin.position.y, 0.0, 1e-6);
}
