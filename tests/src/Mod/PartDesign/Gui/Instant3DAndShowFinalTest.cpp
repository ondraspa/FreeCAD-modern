// SPDX-License-Identifier: LGPL-2.1-or-later

#include <gtest/gtest.h>
#include "src/App/InitApplication.h"

#include <App/Application.h>
#include <App/Document.h>
#include <App/Expression.h>
#include <App/ObjectIdentifier.h>
#include <Mod/Part/App/Geometry.h>
#include <Mod/PartDesign/App/Body.h>
#include <Mod/PartDesign/App/FeatureChamfer.h>
#include <Mod/PartDesign/App/FeatureFillet.h>
#include <Mod/PartDesign/App/FeaturePad.h>
#include <Mod/PartDesign/App/FeaturePocket.h>
#include <Mod/PartDesign/Gui/Instant3DHelper.h>
#include <Mod/Sketcher/App/SketchObject.h>

namespace
{

void addRectToSketch(Sketcher::SketchObject* sketch, double x0, double y0, double x1, double y1)
{
    auto addLine = [sketch](double ax, double ay, double bx, double by) {
        Part::GeomLineSegment seg;
        seg.setPoints(Base::Vector3d(ax, ay, 0.0), Base::Vector3d(bx, by, 0.0));
        sketch->addGeometry(&seg, false);
    };
    addLine(x0, y0, x1, y0);
    addLine(x1, y0, x1, y1);
    addLine(x1, y1, x0, y1);
    addLine(x0, y1, x0, y0);
}

}  // namespace

class Instant3DAndShowFinalTest: public ::testing::Test
{
protected:
    static void SetUpTestSuite()
    {
        tests::initApplication();
    }

    void SetUp() override
    {
        doc = App::GetApplication().newDocument("Instant3D_test", "testUser");
        doc->setMaxUndoStackSize(20);
        body = doc->addObject<PartDesign::Body>("Body");

        baseSketch = doc->addObject<Sketcher::SketchObject>("BaseSketch");
        body->addObject(baseSketch);
        baseSketch->AttachmentSupport.setValue(doc->getObject("XY_Plane"), "");
        baseSketch->MapMode.setValue("FlatFace");
        addRectToSketch(baseSketch, -25.0, -20.0, 25.0, 20.0);

        pad = doc->addObject<PartDesign::Pad>("Pad");
        pad->Profile.setValue(baseSketch);
        pad->Length.setValue(18.0);
        body->addObject(pad);
        doc->recompute();
    }

    void TearDown() override
    {
        App::GetApplication().closeDocument(doc->getName());
    }

    App::Document* doc {nullptr};
    PartDesign::Body* body {nullptr};
    Sketcher::SketchObject* baseSketch {nullptr};
    PartDesign::Pad* pad {nullptr};
};

TEST_F(Instant3DAndShowFinalTest, ResolvesPadAndAppliesValueWithCleanUndo)
{
    auto target = PartDesignGui::Instant3DHelper::resolveTarget(pad);
    ASSERT_TRUE(target.has_value());
    EXPECT_EQ(target->kind, PartDesignGui::Instant3DFeatureKind::Pad);
    EXPECT_EQ(target->propertyName, "Length");
    EXPECT_NEAR(target->value, 18.0, 1e-4);
    EXPECT_NEAR(target->direction.z, 1.0, 1e-4);
    EXPECT_NEAR(target->handleTipPosition().z, 18.0, 1e-3);

    // Selecting the Body resolves directly to its Tip (Pad)
    auto bodyTarget = PartDesignGui::Instant3DHelper::resolveTarget(body);
    ASSERT_TRUE(bodyTarget.has_value());
    EXPECT_EQ(bodyTarget->feature, pad);

    // Apply live value inside a single Undo transaction, then undo and verify exact restoration
    doc->openTransaction("Instant3D: Pad Length");
    ASSERT_TRUE(PartDesignGui::Instant3DHelper::applyValue(*target, 32.5, true));
    doc->commitTransaction();

    EXPECT_NEAR(pad->Length.getValue(), 32.5, 1e-4);
    EXPECT_NEAR(pad->Shape.getShape().getBoundBox().MaxZ, 32.5, 1e-2);

    doc->undo();
    doc->recompute();
    EXPECT_NEAR(pad->Length.getValue(), 18.0, 1e-4);
    EXPECT_NEAR(pad->Shape.getShape().getBoundBox().MaxZ, 18.0, 1e-2);
}

TEST_F(Instant3DAndShowFinalTest, ResolvesPocketFilletAndChamferTargets)
{
    // Add Pocket on top face of Pad
    auto* pocketSketch = doc->addObject<Sketcher::SketchObject>("PocketSketch");
    body->addObject(pocketSketch);
    pocketSketch->AttachmentSupport.setValue(doc->getObject("XY_Plane"), "");
    pocketSketch->MapMode.setValue("FlatFace");
    pocketSketch->AttachmentOffset.setValue(Base::Placement(
        Base::Vector3d(0.0, 0.0, 18.0),
        Base::Rotation()
    ));
    Part::GeomCircle circle;
    circle.setRadius(6.0);
    pocketSketch->addGeometry(&circle, false);

    auto* pocket = doc->addObject<PartDesign::Pocket>("Pocket");
    pocket->Profile.setValue(pocketSketch);
    pocket->Length.setValue(7.0);
    body->addObject(pocket);
    doc->recompute();

    auto pocketTarget = PartDesignGui::Instant3DHelper::resolveTarget(pocket);
    ASSERT_TRUE(pocketTarget.has_value());
    EXPECT_EQ(pocketTarget->kind, PartDesignGui::Instant3DFeatureKind::Pocket);
    EXPECT_NEAR(pocketTarget->value, 7.0, 1e-4);
    EXPECT_NEAR(pocketTarget->direction.z, -1.0, 1e-4);
    ASSERT_TRUE(PartDesignGui::Instant3DHelper::applyValue(*pocketTarget, 10.0, true));
    EXPECT_NEAR(pocket->Length.getValue(), 10.0, 1e-4);

    // Add Fillet on Edge1
    auto* fillet = doc->addObject<PartDesign::Fillet>("Fillet");
    fillet->Base.setValue(pocket, {"Edge1"});
    fillet->Radius.setValue(2.0);
    body->addObject(fillet);
    doc->recompute();

    auto filletTarget = PartDesignGui::Instant3DHelper::resolveTarget(fillet);
    ASSERT_TRUE(filletTarget.has_value());
    EXPECT_EQ(filletTarget->kind, PartDesignGui::Instant3DFeatureKind::Fillet);
    EXPECT_NEAR(filletTarget->value, 2.0, 1e-4);
    ASSERT_TRUE(PartDesignGui::Instant3DHelper::applyValue(*filletTarget, 3.0, true));
    EXPECT_NEAR(fillet->Radius.getValue(), 3.0, 1e-4);

    // Add Chamfer on a clean straight edge distinct from the filleted edge
    auto* chamfer = doc->addObject<PartDesign::Chamfer>("Chamfer");
    const auto filletEdges = fillet->Shape.getShape().getSubTopoShapes(TopAbs_EDGE);
    std::string chamferEdgeName = "Edge1";
    for (std::size_t idx = 0; idx < filletEdges.size(); ++idx) {
        const auto bb = filletEdges[idx].getBoundBox();
        // Pick a long straight bottom edge along X (y == -20, z == 0) untouched by the top pocket/fillet
        if (std::abs(bb.MinZ) < 1e-3 && std::abs(bb.MaxZ) < 1e-3 && bb.LengthX() > 40.0) {
            chamferEdgeName = "Edge" + std::to_string(idx + 1);
            break;
        }
    }
    chamfer->Base.setValue(fillet, {chamferEdgeName});
    chamfer->Size.setValue(1.5);
    body->addObject(chamfer);
    doc->recompute();
    ASSERT_FALSE(chamfer->isError()) << chamfer->getStatusString();

    auto chamferTarget = PartDesignGui::Instant3DHelper::resolveTarget(chamfer);
    ASSERT_TRUE(chamferTarget.has_value());
    EXPECT_EQ(chamferTarget->kind, PartDesignGui::Instant3DFeatureKind::Chamfer);
    EXPECT_NEAR(chamferTarget->value, 1.5, 1e-4);
    ASSERT_TRUE(PartDesignGui::Instant3DHelper::applyValue(*chamferTarget, 2.25, true));
    EXPECT_NEAR(chamfer->Size.getValue(), 2.25, 1e-4);
}

TEST_F(Instant3DAndShowFinalTest, ExpressionDrivenPropertyIsProtected)
{
    pad->setExpression(App::ObjectIdentifier::parse(pad, "Length"), App::Expression::parse(pad, "10 + 5"));
    doc->recompute();

    auto target = PartDesignGui::Instant3DHelper::resolveTarget(pad);
    ASSERT_TRUE(target.has_value());
    EXPECT_TRUE(target->hasExpression);
    EXPECT_FALSE(PartDesignGui::Instant3DHelper::applyValue(*target, 40.0, true));
    EXPECT_NEAR(pad->Length.getValue(), 15.0, 1e-4);
}

TEST_F(Instant3DAndShowFinalTest, ShowFinalCapturesTipSnapshotOnlyForMidTreeEdits)
{
    // Editing the current Tip itself (Pad when Pad == Tip) should NOT offer Show Final
    EXPECT_FALSE(PartDesignGui::Instant3DHelper::captureShowFinalSnapshot(pad).has_value());

    // Editing the BaseSketch (earlier than Tip Pad) DOES capture the final Body Tip snapshot
    auto sketchSnap = PartDesignGui::Instant3DHelper::captureShowFinalSnapshot(baseSketch);
    ASSERT_TRUE(sketchSnap.has_value());
    EXPECT_EQ(sketchSnap->body, body);
    EXPECT_EQ(sketchSnap->tipFeature, pad);
    EXPECT_FALSE(sketchSnap->finalShape.isNull());

    // Add a downstream Pad2 so Pad becomes a mid-tree feature
    auto* sketch2 = doc->addObject<Sketcher::SketchObject>("BossSketch");
    body->addObject(sketch2);
    sketch2->AttachmentSupport.setValue(doc->getObject("XY_Plane"), "");
    sketch2->MapMode.setValue("FlatFace");
    sketch2->AttachmentOffset.setValue(Base::Placement(
        Base::Vector3d(0.0, 0.0, 18.0),
        Base::Rotation()
    ));
    addRectToSketch(sketch2, -10.0, -8.0, 10.0, 8.0);

    auto* pad2 = doc->addObject<PartDesign::Pad>("Pad2");
    pad2->Profile.setValue(sketch2);
    pad2->Length.setValue(14.0);
    body->addObject(pad2);
    doc->recompute();

    // Now editing Pad (mid-tree) captures the final Tip (Pad2, height 32 mm)!
    auto midSnap = PartDesignGui::Instant3DHelper::captureShowFinalSnapshot(pad);
    ASSERT_TRUE(midSnap.has_value());
    EXPECT_EQ(midSnap->tipFeature, pad2);
    EXPECT_NEAR(midSnap->finalShape.getBoundBox().MaxZ, 32.0, 1e-2);

    // Editing Pad2 (the Tip itself) does NOT show a duplicate ghost
    EXPECT_FALSE(PartDesignGui::Instant3DHelper::captureShowFinalSnapshot(pad2).has_value());
}
