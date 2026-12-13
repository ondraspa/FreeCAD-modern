// SPDX-License-Identifier: LGPL-2.1-or-later

#include <gtest/gtest.h>

#include <cmath>
#include <string>
#include <vector>

#include <src/App/InitApplication.h>
#include <App/Application.h>
#include <App/Document.h>
#include <App/Part.h>
#include <Base/Interpreter.h>
#include <Base/Placement.h>
#include <Base/Rotation.h>
#include <Base/Vector3D.h>
#include <Mod/Part/App/FeaturePartBox.h>
#include <Mod/Part/App/FeaturePartCut.h>
#include <Mod/Part/App/PrimitiveFeature.h>
#include <Mod/TechDraw/App/DimensionAuto3D.h>
#include <Mod/TechDraw/App/DrawPage.h>
#include <Mod/TechDraw/App/DrawSVGTemplate.h>
#include <Mod/TechDraw/App/DrawViewDimension.h>
#include <Mod/TechDraw/App/DrawViewPart.h>
#include <Mod/TechDraw/App/Geometry.h>

class TestDimensionAuto3D: public ::testing::Test
{
protected:
    static void SetUpTestSuite()
    {
        tests::initApplication();
        Base::Interpreter().loadModule("Part");
        Base::Interpreter().loadModule("TechDraw");
    }

    void SetUp() override
    {
        _docName = App::GetApplication().getUniqueDocumentName("td_auto3d");
        _doc = App::GetApplication().newDocument(_docName.c_str(), "testUser");
        _page = _doc->addObject<TechDraw::DrawPage>("Page");
        auto* tmpl = _doc->addObject<TechDraw::DrawSVGTemplate>("Template");
        const std::string tmplPath = App::Application::getResourceDir()
            + "Mod/TechDraw/Templates/ISO5457/A3/landscape/A3_Landscape_ISO5457_advanced.svg";
        tmpl->Template.setValue(tmplPath.c_str());
        _page->Template.setValue(tmpl);
        _page->Scale.setValue(0.5);  // 1:2 sheet scale
    }

    void TearDown() override
    {
        App::GetApplication().closeDocument(_docName.c_str());
    }

    TechDraw::DrawViewPart* addView(
        App::DocumentObject* source,
        const Base::Vector3d& dir,
        const Base::Vector3d& xDir,
        double rotDeg = 0.0
    )
    {
        auto* view = _doc->addObject<TechDraw::DrawViewPart>("View");
        view->Source.setValues({source});
        view->Direction.setValue(dir);
        view->XDirection.setValue(xDir);
        view->ScaleType.setValue("Page");
        view->Rotation.setValue(rotDeg);
        _page->addView(view, false);
        _doc->recompute();
        return view;
    }

    static std::string findLongestStraightEdge(const TechDraw::DrawViewPart* view)
    {
        const auto edges = view->getEdgeGeometry();
        double bestLen = -1.0;
        int bestIdx = -1;
        for (size_t i = 0; i < edges.size(); ++i) {
            const auto& g = edges[i];
            if (!g || g->getCosmetic() || g->getGeomType() != TechDraw::GeomType::GENERIC) {
                continue;
            }
            auto gen = std::static_pointer_cast<TechDraw::Generic>(g);
            if (gen->points.size() < 2) {
                continue;
            }
            const double len = (gen->points.back() - gen->points.front()).Length();
            if (len > bestLen) {
                bestLen = len;
                bestIdx = static_cast<int>(i);
            }
        }
        return bestIdx >= 0 ? ("Edge" + std::to_string(bestIdx)) : std::string();
    }

    App::Document* doc() const
    {
        return _doc;
    }
    TechDraw::DrawPage* page() const
    {
        return _page;
    }

private:
    std::string _docName;
    App::Document* _doc {};
    TechDraw::DrawPage* _page {};
};

TEST_F(TestDimensionAuto3D, classifiesPrincipalVsAxonometricViews)
{
    auto* box = doc()->addObject<Part::Box>("Box");
    box->Length.setValue(93.81);
    box->Width.setValue(55.0);
    box->Height.setValue(20.0);

    auto* front = addView(box, Base::Vector3d(0.0, -1.0, 0.0), Base::Vector3d(1.0, 0.0, 0.0));
    auto* top = addView(box, Base::Vector3d(0.0, 0.0, 1.0), Base::Vector3d(1.0, 0.0, 0.0));
    auto* left = addView(box, Base::Vector3d(-1.0, 0.0, 0.0), Base::Vector3d(0.0, -1.0, 0.0));
    auto* iso = addView(box, Base::Vector3d(1.0, -1.0, 1.0), Base::Vector3d(1.0, 1.0, 0.0));
    auto* oblique = addView(box, Base::Vector3d(1.0, -2.0, 0.5), Base::Vector3d(2.0, 1.0, 0.0));

    EXPECT_FALSE(TechDraw::DimensionAuto3D::isAxonometricOrObliqueView(front));
    EXPECT_FALSE(TechDraw::DimensionAuto3D::isAxonometricOrObliqueView(top));
    EXPECT_FALSE(TechDraw::DimensionAuto3D::isAxonometricOrObliqueView(left));
    EXPECT_TRUE(TechDraw::DimensionAuto3D::isAxonometricOrObliqueView(iso));
    EXPECT_TRUE(TechDraw::DimensionAuto3D::isAxonometricOrObliqueView(oblique));
}

TEST_F(TestDimensionAuto3D, isometricEdgeMatchesTrueLengthInsteadOfForeshortenedPaperLength)
{
    auto* box = doc()->addObject<Part::Box>("Box");
    box->Length.setValue(93.81);
    box->Width.setValue(55.0);
    box->Height.setValue(20.0);

    auto* topView = addView(box, Base::Vector3d(0.0, 0.0, 1.0), Base::Vector3d(1.0, 0.0, 0.0));
    auto* isoView = addView(box, Base::Vector3d(1.0, -1.0, 1.0), Base::Vector3d(1.0, 1.0, 0.0));

    const std::string topLongEdge = findLongestStraightEdge(topView);
    const std::string isoLongEdge = findLongestStraightEdge(isoView);
    ASSERT_FALSE(topLongEdge.empty());
    ASSERT_FALSE(isoLongEdge.empty());

    // Top view projected dimension at 1:2 scale measures real 93.81 mm
    auto* topDim = doc()->addObject<TechDraw::DrawViewDimension>("TopDim");
    topDim->Type.setValue("Distance");
    topDim->setReferences2d({TechDraw::ReferenceEntry(topView, topLongEdge)});
    topDim->MeasureType.setValue("Projected");
    page()->addView(topDim, false);
    doc()->recompute();
    EXPECT_NEAR(topDim->getDimValue(), 93.81, 1e-2);

    // Isometric view projected dimension is foreshortened by sqrt(2/3) ≈ 76.60 mm
    auto* isoDim = doc()->addObject<TechDraw::DrawViewDimension>("IsoDim");
    isoDim->Type.setValue("Distance");
    isoDim->setReferences2d({TechDraw::ReferenceEntry(isoView, isoLongEdge)});
    isoDim->MeasureType.setValue("Projected");
    page()->addView(isoDim, false);
    doc()->recompute();
    EXPECT_NEAR(isoDim->getDimValue(), 93.81 * std::sqrt(2.0 / 3.0), 1e-2);

    // Switching MeasureType to True auto-resolves References3D and yields exact 93.81 mm!
    isoDim->MeasureType.setValue("True");
    doc()->recompute();
    EXPECT_TRUE(isoDim->has3DReferences());
    EXPECT_NEAR(isoDim->getDimValue(), 93.81, 1e-2);

    // Toggling back to Projected and True again stays exact
    isoDim->MeasureType.setValue("Projected");
    doc()->recompute();
    EXPECT_NEAR(isoDim->getDimValue(), 93.81 * std::sqrt(2.0 / 3.0), 1e-2);

    isoDim->MeasureType.setValue("True");
    doc()->recompute();
    EXPECT_NEAR(isoDim->getDimValue(), 93.81, 1e-2);
}

TEST_F(TestDimensionAuto3D, isometricParallelEdgesAndRightAngleAndVertices)
{
    auto* box = doc()->addObject<Part::Box>("Box");
    box->Length.setValue(93.81);
    box->Width.setValue(55.0);
    box->Height.setValue(20.0);

    auto* isoView = addView(box, Base::Vector3d(1.0, -1.0, 1.0), Base::Vector3d(1.0, 1.0, 0.0));
    const auto edges = isoView->getEdgeGeometry();

    // Collect projected 93.81 mm edges (parallel to X) and 55.0 mm edges (parallel to Y)
    std::vector<std::string> longEdges;
    std::vector<std::string> medEdges;
    const double expectedLong2d = 93.81 * std::sqrt(2.0 / 3.0) * 0.5;
    const double expectedMed2d = 55.0 * std::sqrt(2.0 / 3.0) * 0.5;
    for (size_t i = 0; i < edges.size(); ++i) {
        if (!edges[i] || edges[i]->getGeomType() != TechDraw::GeomType::GENERIC) {
            continue;
        }
        auto gen = std::static_pointer_cast<TechDraw::Generic>(edges[i]);
        if (gen->points.size() < 2) {
            continue;
        }
        const double len = (gen->points.back() - gen->points.front()).Length();
        if (std::abs(len - expectedLong2d) < 0.2) {
            longEdges.push_back("Edge" + std::to_string(i));
        }
        else if (std::abs(len - expectedMed2d) < 0.2) {
            medEdges.push_back("Edge" + std::to_string(i));
        }
    }
    ASSERT_GE(longEdges.size(), 2U);
    ASSERT_GE(medEdges.size(), 1U);

    // Parallel edges distance in True 3D mode must return real 3D spacing (not 0.0!)
    auto* parDim = doc()->addObject<TechDraw::DrawViewDimension>("ParDim");
    parDim->Type.setValue("Distance");
    parDim->setReferences2d({
        TechDraw::ReferenceEntry(isoView, longEdges[0]),
        TechDraw::ReferenceEntry(isoView, longEdges[1]),
    });
    parDim->MeasureType.setValue("True");
    page()->addView(parDim, false);
    doc()->recompute();
    const double parVal = parDim->getDimValue();
    // Distance between two parallel X-edges on a 55x20 box is 55.0, 20.0, or sqrt(55^2+20^2)=58.5235
    const bool validParDist = std::abs(parVal - 55.0) < 1e-2 || std::abs(parVal - 20.0) < 1e-2
        || std::abs(parVal - std::hypot(55.0, 20.0)) < 1e-2;
    EXPECT_TRUE(validParDist) << "Unexpected parallel 3D distance: " << parVal;

    // Angle between a 93.81 mm X-edge and a 55.0 mm Y-edge in isometric view:
    // Projected angle is 60° or 120°, True 3D angle must be exactly 90°!
    auto* angDim = doc()->addObject<TechDraw::DrawViewDimension>("AngDim");
    angDim->Type.setValue("Angle");
    angDim->setReferences2d({
        TechDraw::ReferenceEntry(isoView, longEdges[0]),
        TechDraw::ReferenceEntry(isoView, medEdges[0]),
    });
    angDim->MeasureType.setValue("True");
    page()->addView(angDim, false);
    doc()->recompute();
    EXPECT_NEAR(angDim->getDimValue(), 90.0, 1e-2);
}

TEST_F(TestDimensionAuto3D, isometricProjectedCircleEllipseMeasuresTrueDiameterAndRadius)
{
    auto* plate = doc()->addObject<Part::Box>("Plate");
    plate->Length.setValue(80.0);
    plate->Width.setValue(60.0);
    plate->Height.setValue(12.0);

    auto* cyl = doc()->addObject<Part::Cylinder>("HoleCyl");
    cyl->Radius.setValue(12.0);  // Diameter = 24.0 mm
    cyl->Height.setValue(20.0);
    cyl->Placement.setValue(Base::Placement(Base::Vector3d(40.0, 30.0, -4.0), Base::Rotation()));

    auto* cut = doc()->addObject<Part::Cut>("PlateWithHole");
    cut->Base.setValue(plate);
    cut->Tool.setValue(cyl);
    doc()->recompute();

    auto* isoView = addView(cut, Base::Vector3d(1.0, -1.0, 1.0), Base::Vector3d(1.0, 1.0, 0.0));
    const auto edges = isoView->getEdgeGeometry();

    std::string ellipseEdge;
    for (size_t i = 0; i < edges.size(); ++i) {
        if (!edges[i] || edges[i]->getCosmetic()) {
            continue;
        }
        const auto gt = edges[i]->getGeomType();
        if (gt == TechDraw::GeomType::ELLIPSE || gt == TechDraw::GeomType::ARCOFELLIPSE
            || gt == TechDraw::GeomType::BSPLINE) {
            auto res = TechDraw::DimensionAuto3D::resolve3dReferencesFrom2d(
                isoView,
                {TechDraw::ReferenceEntry(isoView, "Edge" + std::to_string(i))}
            );
            if (res.size() == 1 && TechDraw::DimensionAuto3D::is3dCircularReference(res.front())) {
                ellipseEdge = "Edge" + std::to_string(i);
                break;
            }
        }
    }
    ASSERT_FALSE(ellipseEdge.empty()) << "Expected projected circular hole to resolve to 3D circle";

    auto* diaDim = doc()->addObject<TechDraw::DrawViewDimension>("DiaDim");
    diaDim->Type.setValue("Diameter");
    diaDim->setReferences2d({TechDraw::ReferenceEntry(isoView, ellipseEdge)});
    diaDim->MeasureType.setValue("True");
    page()->addView(diaDim, false);

    auto* radDim = doc()->addObject<TechDraw::DrawViewDimension>("RadDim");
    radDim->Type.setValue("Radius");
    radDim->setReferences2d({TechDraw::ReferenceEntry(isoView, ellipseEdge)});
    radDim->MeasureType.setValue("True");
    page()->addView(radDim, false);

    doc()->recompute();
    EXPECT_NEAR(diaDim->getDimValue(), 24.0, 1e-2);
    EXPECT_NEAR(radDim->getDimValue(), 12.0, 1e-2);
}

TEST_F(TestDimensionAuto3D, rotatedViewAndPlacedPartResolveExact3dLength)
{
    auto* box = doc()->addObject<Part::Box>("PlacedBox");
    box->Length.setValue(93.81);
    box->Width.setValue(55.0);
    box->Height.setValue(20.0);
    box->Placement.setValue(
        Base::Placement(
            Base::Vector3d(42.5, -18.0, 11.2),
            Base::Rotation(Base::Vector3d(0.0, 0.0, 1.0), Base::toRadians(23.0))
        )
    );
    doc()->recompute();

    auto* isoView
        = addView(box, Base::Vector3d(1.0, -1.0, 1.0), Base::Vector3d(1.0, 1.0, 0.0), 25.0);
    const std::string isoLongEdge = findLongestStraightEdge(isoView);
    ASSERT_FALSE(isoLongEdge.empty());

    auto* isoDim = doc()->addObject<TechDraw::DrawViewDimension>("RotIsoDim");
    isoDim->Type.setValue("Distance");
    isoDim->setReferences2d({TechDraw::ReferenceEntry(isoView, isoLongEdge)});
    isoDim->MeasureType.setValue("True");
    page()->addView(isoDim, false);
    doc()->recompute();

    EXPECT_TRUE(isoDim->has3DReferences());
    EXPECT_NEAR(isoDim->getDimValue(), 93.81, 1e-2);
}

TEST_F(TestDimensionAuto3D, isometricTwoVerticesAndVertexToEdgeTrueDistance)
{
    auto* box = doc()->addObject<Part::Box>("Box");
    box->Length.setValue(93.81);
    box->Width.setValue(55.0);
    box->Height.setValue(20.0);

    auto* isoView = addView(box, Base::Vector3d(1.0, -1.0, 1.0), Base::Vector3d(1.0, 1.0, 0.0));
    const auto verts = isoView->getVertexGeometry();
    ASSERT_GE(verts.size(), 2U);

    // Find the two projected vertices corresponding to the endpoints of the longest 93.81 mm edge
    const std::string isoLongEdge = findLongestStraightEdge(isoView);
    ASSERT_FALSE(isoLongEdge.empty());
    const int longEdgeIdx = TechDraw::DrawUtil::getIndexFromName(isoLongEdge);
    auto gen = std::static_pointer_cast<TechDraw::Generic>(isoView->getGeomByIndex(longEdgeIdx));
    ASSERT_NE(gen, nullptr);
    const Base::Vector3d e0 = gen->points.front();
    const Base::Vector3d e1 = gen->points.back();

    std::string v0Sub;
    std::string v1Sub;
    std::string farVertSub;
    double bestFar = -1.0;
    for (size_t i = 0; i < verts.size(); ++i) {
        if (!verts[i] || verts[i]->getCosmetic()) {
            continue;
        }
        const Base::Vector3d p = verts[i]->point();
        if ((p - e0).Length() < 0.05) {
            v0Sub = "Vertex" + std::to_string(i);
        }
        else if ((p - e1).Length() < 0.05) {
            v1Sub = "Vertex" + std::to_string(i);
        }
        else {
            const double d = std::min((p - e0).Length(), (p - e1).Length());
            if (d > bestFar) {
                bestFar = d;
                farVertSub = "Vertex" + std::to_string(i);
            }
        }
    }
    ASSERT_FALSE(v0Sub.empty());
    ASSERT_FALSE(v1Sub.empty());
    ASSERT_FALSE(farVertSub.empty());

    // Two-vertex True 3D distance must equal exact 93.81 mm
    auto* vvDim = doc()->addObject<TechDraw::DrawViewDimension>("VertVertDim");
    vvDim->Type.setValue("Distance");
    vvDim->setReferences2d({
        TechDraw::ReferenceEntry(isoView, v0Sub),
        TechDraw::ReferenceEntry(isoView, v1Sub),
    });
    vvDim->MeasureType.setValue("True");
    page()->addView(vvDim, false);

    // Vertex-to-edge True 3D distance must resolve without throwing (tests getPointsEdgeVert 3D fix)
    auto* veDim = doc()->addObject<TechDraw::DrawViewDimension>("VertEdgeDim");
    veDim->Type.setValue("Distance");
    veDim->setReferences2d({
        TechDraw::ReferenceEntry(isoView, farVertSub),
        TechDraw::ReferenceEntry(isoView, isoLongEdge),
    });
    veDim->MeasureType.setValue("True");
    page()->addView(veDim, false);

    doc()->recompute();
    EXPECT_TRUE(vvDim->has3DReferences());
    EXPECT_NEAR(vvDim->getDimValue(), 93.81, 1e-2);

    EXPECT_TRUE(veDim->has3DReferences());
    const double veVal = veDim->getDimValue();
    const bool validVe = std::abs(veVal - 55.0) < 1e-2 || std::abs(veVal - 20.0) < 1e-2
        || std::abs(veVal - std::hypot(55.0, 20.0)) < 1e-2;
    EXPECT_TRUE(validVe) << "Unexpected vertex-to-edge 3D distance: " << veVal;
}

TEST_F(TestDimensionAuto3D, appPartContainerResolvesSubNameAndTrueLength)
{
    auto* partContainer = doc()->addObject<App::Part>("AssemblyPart");
    partContainer->Placement.setValue(
        Base::Placement(
            Base::Vector3d(15.0, 25.0, -10.0),
            Base::Rotation(Base::Vector3d(0.0, 0.0, 1.0), Base::toRadians(15.0))
        )
    );
    auto* box = doc()->addObject<Part::Box>("NestedBox");
    box->Length.setValue(93.81);
    box->Width.setValue(55.0);
    box->Height.setValue(20.0);
    partContainer->addObject(box);
    doc()->recompute();

    auto* isoView
        = addView(partContainer, Base::Vector3d(1.0, -1.0, 1.0), Base::Vector3d(1.0, 1.0, 0.0));
    const std::string isoLongEdge = findLongestStraightEdge(isoView);
    ASSERT_FALSE(isoLongEdge.empty());

    auto* isoDim = doc()->addObject<TechDraw::DrawViewDimension>("PartContainerIsoDim");
    isoDim->Type.setValue("Distance");
    isoDim->setReferences2d({TechDraw::ReferenceEntry(isoView, isoLongEdge)});
    isoDim->MeasureType.setValue("True");
    page()->addView(isoDim, false);
    doc()->recompute();

    EXPECT_TRUE(isoDim->has3DReferences());
    EXPECT_NEAR(isoDim->getDimValue(), 93.81, 1e-2);
}

