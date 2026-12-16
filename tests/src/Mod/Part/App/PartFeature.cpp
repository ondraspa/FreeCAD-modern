// SPDX-License-Identifier: LGPL-2.1-or-later

#include <cmath>
#include <gtest/gtest.h>

#include <numbers>

#include <boost/core/ignore_unused.hpp>
#include <App/FeaturePython.h>
#include <App/PropertyLinks.h>
#include "Mod/Part/App/FeaturePartCommon.h"
#include "Mod/Part/App/Datums.h"
#include <src/App/InitApplication.h>
#include <App/Origin.h>
#include <BRepAdaptor_Curve.hxx>
#include <BRepBuilderAPI_MakeVertex.hxx>
#include <BRepPrimAPI_MakeBox.hxx>
#include <Precision.hxx>
#include <TopoDS.hxx>
#include "PartTestHelpers.h"
#include "App/MappedElement.h"
#include <Base/Interpreter.h>

using namespace Part;
using namespace PartTestHelpers;

class FeaturePartTest: public ::testing::Test, public PartTestHelperClass
{
protected:
    static void SetUpTestSuite()
    {
        tests::initApplication();
    }


    void SetUp() override
    {
        createTestDoc();
        _common = _doc->addObject<Common>();
    }

    void TearDown() override
    {}

    Common* _common = nullptr;  // NOLINT Can't be private in a test framework
};

TEST_F(FeaturePartTest, testGetElementName)
{
    // Arrange
    _common->Base.setValue(_boxes[0]);
    _common->Tool.setValue(_boxes[1]);

    // Act
    _common->execute();
    const TopoShape& ts = _common->Shape.getShape();

    auto namePair = _common->getElementName("test");
    auto namePairExport = _common->getElementName("test", App::GeoFeature::Export);
    auto namePairSelf = _common->getElementName(nullptr);
    // Assert
    EXPECT_STREQ(namePair.newName.c_str(), "");
    EXPECT_STREQ(namePair.oldName.c_str(), "test");
    EXPECT_STREQ(namePairExport.newName.c_str(), "");
    EXPECT_STREQ(namePairExport.oldName.c_str(), "test");
    EXPECT_STREQ(namePairSelf.newName.c_str(), "");
    EXPECT_STREQ(namePairSelf.oldName.c_str(), "");
    EXPECT_EQ(ts.getElementMap().size(), 26);
    // TBD
}

TEST_F(FeaturePartTest, create)
{
    // Arrange

    // A shape that will be passed to the various calls of Feature::create
    auto shape {TopoShape(BRepBuilderAPI_MakeVertex(gp_Pnt(1.0, 1.0, 1.0)).Vertex(), 1)};

    auto otherDocName {App::GetApplication().getUniqueDocumentName("otherDoc")};
    // Another document where it will be created a shape
    auto otherDoc {App::GetApplication().newDocument(otherDocName.c_str(), "otherDocUser")};

    // _doc is populated by PartTestHelperClass::createTestDoc. Making it an empty document
    _doc->clearDocument();

    // Setting the active document back to _doc otherwise the first 3 calls to Feature::create will
    // act on otherDoc
    App::GetApplication().setActiveDocument(_doc);

    // Act

    // A feature with an empty TopoShape
    auto featureNoShape {Feature::create(TopoShape())};

    // A feature with a TopoShape
    auto featureNoName {Feature::create(shape)};

    // A feature with a TopoShape and a name
    auto featureNoDoc {Feature::create(shape, "Vertex")};

    // A feature with a TopoShape and a name in the document otherDoc
    auto feature {Feature::create(shape, "Vertex", otherDoc)};

    // Assert

    // Check that the shapes have been added. Only featureNoShape should return an empty shape, the
    // others should have it as TopoShape shape is passed as argument
    EXPECT_TRUE(featureNoShape->Shape.getValue().IsNull());
    EXPECT_FALSE(featureNoName->Shape.getValue().IsNull());
    EXPECT_FALSE(featureNoDoc->Shape.getValue().IsNull());
    EXPECT_FALSE(feature->Shape.getValue().IsNull());

    // Check the features names

    // Without a name the feature's name will be set to "Shape"
    EXPECT_STREQ(_doc->getObjectName(featureNoShape), "Shape");

    // In _doc there's already a shape with name "Shape" and, as there can't be duplicated names in
    // the same document, the other feature will get an unique name that will still contain "Shape"
    EXPECT_STREQ(_doc->getObjectName(featureNoName), "Shape001");

    // There aren't other features with name "Vertex" in _doc, therefore that name will be assigned
    // without modifications
    EXPECT_STREQ(_doc->getObjectName(featureNoDoc), "Vertex");

    // The feature is created in otherDoc, which doesn't have other features and thertherefore the
    // feature's name will be assigned without modifications
    EXPECT_STREQ(otherDoc->getObjectName(feature), "Vertex");

    // Check that the features have been created in the correct document

    // The first 3 calls to Feature::create acts on _doc, which is empty, and therefore the number
    // of features in that document is the same of the features created with Feature::create
    EXPECT_EQ(_doc->getObjects().size(), 3);

    // The last call to Feature::create acts on otherDoc, which is empty, and therefore that
    // document will have only 1 feature
    EXPECT_EQ(otherDoc->getObjects().size(), 1);
}

TEST_F(FeaturePartTest, getElementHistory)
{
    // Arrange
    const char* name2 = "Edge2";  // Edge, Vertex, or Face. will work here.
    // Act
    auto result = Feature::getElementHistory(_boxes[0], name2, true, false);
    Data::HistoryItem histItem = result.front();
    // Assert
    EXPECT_EQ(result.size(), 1);
    EXPECT_NE(histItem.tag, 0);  // Make sure we have one.  It will vary.
    EXPECT_EQ(histItem.index.getIndex(), 2);
    EXPECT_STREQ(histItem.index.getType(), "Edge");
    EXPECT_STREQ(histItem.element.toString().c_str(), name2);
    EXPECT_EQ(histItem.obj, _boxes[0]);
}

TEST_F(FeaturePartTest, getElementHistoryNullName)
{
    // Act
    auto result = Feature::getElementHistory(_boxes[0], nullptr, true, false);
    // Assert
    ASSERT_EQ(result.size(), 1);
    EXPECT_EQ(result.front().tag, _boxes[0]->getID());
    EXPECT_FALSE(result.front().index);
    EXPECT_FALSE(result.front().element);
    EXPECT_EQ(result.front().obj, _boxes[0]);
}

TEST_F(FeaturePartTest, getRelatedElements)
{
    // Arrange
    _common->Base.setValue(_boxes[0]);
    _common->Tool.setValue(_boxes[1]);
    // Act
    _common->execute();
    auto label1 = _common->Label.getValue();
    auto label2 = _boxes[1]->Label.getValue();
    const TopoShape& ts = _common->Shape.getShape();
    boost::ignore_unused(ts);
    auto result = Feature::getRelatedElements(
        _doc->getObject(label1),
        "Edge2",
        HistoryTraceType::followTypeChange,
        true
    );
    auto result2 = Feature::getRelatedElements(
        _doc->getObject(label2),
        "Edge1",
        HistoryTraceType::followTypeChange,
        true
    );
    // Assert
    EXPECT_EQ(result.size(), 1);   // Found the one.
    EXPECT_EQ(result2.size(), 0);  // No element map, so no related elements
    // The results are always going to vary, so we can't test for specific values:
    // EXPECT_STREQ(result.front().name.toString().c_str(),"Edge3;:M;CMN;:H38d:7,E");
}

// Note that this test is pretty trivial and useless .. but the method in question is never
// called in the codebase.
TEST_F(FeaturePartTest, getElementFromSource)
{
    // Arrange
    _common->Base.setValue(_boxes[0]);
    _common->Tool.setValue(_boxes[1]);
    App::DocumentObject sourceObject;
    //    const char *sourceSubElement;
    // Act
    _common->execute();
    auto label1 = _common->Label.getValue();
    auto label2 = _boxes[1]->Label.getValue();
    const TopoShape& ts = _common->Shape.getShape();
    boost::ignore_unused(label1);
    boost::ignore_unused(label2);
    boost::ignore_unused(ts);
    auto element = Feature::getElementFromSource(
        _common,
        "Part__Box001",  // "Edge1",
        _boxes[0],
        "Face1",  // "Edge1",
        false
    );
    // Assert
    EXPECT_EQ(element.size(), 0);
}

TEST_F(FeaturePartTest, getSubObject)
{
    // Arrange
    _common->Base.setValue(_boxes[0]);
    _common->Tool.setValue(_boxes[1]);
    App::DocumentObject sourceObject;
    PyObject* pyObj;
    Base::PyGILStateLocker lock;  // getSubObject builds a Python wrapper for the shape
    // Act
    _common->execute();
    auto result = _boxes[1]->getSubObject("Face5", &pyObj, nullptr, false, 10);
    // Assert
    ASSERT_NE(result, nullptr);
    EXPECT_STREQ(result->getNameInDocument(), "Part__Box001");
}

TEST_F(FeaturePartTest, getElementTypes)
{
    Part::Feature pf;
    std::vector<const char*> types = pf.getElementTypes();

    EXPECT_EQ(types.size(), 3);
    EXPECT_STREQ(types[0], "Face");
    EXPECT_STREQ(types[1], "Edge");
    EXPECT_STREQ(types[2], "Vertex");
}

TEST_F(FeaturePartTest, getComplexElementTypes)
{
    Part::TopoShape shape;
    std::vector<const char*> types = shape.getElementTypes();

    EXPECT_EQ(types.size(), 3);
    EXPECT_STREQ(types[0], "Face");
    EXPECT_STREQ(types[1], "Edge");
    EXPECT_STREQ(types[2], "Vertex");
}

TEST_F(FeaturePartTest, tier2CarrierGeometryRecoversUniqueTrimmedFaceAndRejectsAmbiguousSplitEdge)
{
    // Build a 20x20x10 block in a Part::Feature and link to its top Face (z=10) and top Edge (y=0,z=10)
    auto* baseFeat = _doc->addObject<Part::Feature>("CarrierBase");
    Part::TopoShape initialBox(BRepPrimAPI_MakeBox(20.0, 20.0, 10.0).Shape(), 1);
    baseFeat->Shape.setValue(initialBox);

    // Find top planar face (z=10) and top front edge (y=0, z=10, x in [0, 20])
    std::string topFaceName;
    std::string frontTopEdgeName;
    for (unsigned long i = 1; i <= initialBox.countSubShapes(TopAbs_FACE); ++i) {
        const auto face = initialBox.getSubTopoShape(TopAbs_FACE, i);
        const auto bb = face.getBoundBox();
        if (std::abs(bb.MinZ - 10.0) < 1e-4 && std::abs(bb.MaxZ - 10.0) < 1e-4) {
            topFaceName = "Face" + std::to_string(i);
            break;
        }
    }
    for (unsigned long i = 1; i <= initialBox.countSubShapes(TopAbs_EDGE); ++i) {
        const auto edge = initialBox.getSubTopoShape(TopAbs_EDGE, i);
        const auto bb = edge.getBoundBox();
        if (std::abs(bb.MinZ - 10.0) < 1e-4 && std::abs(bb.MaxZ - 10.0) < 1e-4
            && std::abs(bb.MinY) < 1e-4 && std::abs(bb.MaxY) < 1e-4
            && std::abs(bb.MaxX - 20.0) < 1e-4) {
            frontTopEdgeName = "Edge" + std::to_string(i);
            break;
        }
    }
    ASSERT_FALSE(topFaceName.empty());
    ASSERT_FALSE(frontTopEdgeName.empty());

    // Create a downstream link referencing both elements so Feature::onBeforeChange caches them
    auto* linkObj = _doc->addObject<Part::Feature>("RefHolder");
    auto* linkProp = static_cast<App::PropertyLinkSub*>(
        linkObj->addDynamicProperty("App::PropertyLinkSub", "Refs")
    );
    ASSERT_NE(linkProp, nullptr);
    linkProp->setValue(baseFeat, {topFaceName, frontTopEdgeName});

    // Case 1: Trim all 4 corners on X/Y (shifting vertices well past 0.1% drift) while keeping z=10 plane
    // and trimming frontTopEdge at one end (x in [4, 16]) -> unique carrier match for BOTH face and edge!
    Part::TopoShape trimmedBox(BRepPrimAPI_MakeBox(12.0, 12.0, 10.0).Shape(), 2);
    Base::Matrix4D mat;
    mat.move(4.0, 0.0, 0.0);
    trimmedBox.transformShape(mat, true);
    baseFeat->Shape.setValue(trimmedBox);

    const auto faceMatches = baseFeat->searchElementCache(
        topFaceName,
        Data::SearchOption::AdaptiveTolerance
    );
    EXPECT_EQ(faceMatches.size(), 1);

    const auto edgeMatches = baseFeat->searchElementCache(
        frontTopEdgeName,
        Data::SearchOption::AdaptiveTolerance
    );
    EXPECT_EQ(edgeMatches.size(), 1);

    // Cached ghost shape should remain accessible even when queried with missing '?' prefix
    const auto ghostFace = baseFeat->getCachedElementShape(("?" + topFaceName).c_str());
    EXPECT_FALSE(ghostFace.isNull());

    // Case 2 (Negative ambiguity test): Split frontTopEdge in the middle into TWO collinear overlapping
    // segments [0, 8] and [12, 20] by cutting a central notch -> MUST reject and return empty!
    baseFeat->Shape.setValue(initialBox);
    linkProp->setValue(baseFeat, {frontTopEdgeName});

    Part::TopoShape notch(BRepPrimAPI_MakeBox(4.0, 8.0, 10.0).Shape(), 3);
    Base::Matrix4D notchMat;
    notchMat.move(8.0, -1.0, 0.0);
    notch.transformShape(notchMat, true);
    Part::TopoShape notched = initialBox.makeElementCut(notch.getShape());
    baseFeat->Shape.setValue(notched);

    const auto ambiguousEdgeMatches = baseFeat->searchElementCache(
        frontTopEdgeName,
        Data::SearchOption::AdaptiveTolerance
    );
    EXPECT_TRUE(ambiguousEdgeMatches.empty());

    // Ghost edge must be preserved for 3D Reference Repair preview
    const auto ghostEdge = baseFeat->getCachedElementShape(("?" + frontTopEdgeName).c_str());
    EXPECT_FALSE(ghostEdge.isNull());
}

static gp_Dir lineShapeDirection(const App::DocumentObject* obj)
{
    auto shape = Feature::getTopoShape(obj, ShapeOption::ResolveLink | ShapeOption::Transform);
    return BRepAdaptor_Curve(TopoDS::Edge(shape.getSubShape(TopAbs_EDGE, 1))).Line().Direction();
}

TEST_F(FeaturePartTest, lineShapeFollowsOwnBaseDirection)
{
    auto origin = _doc->addObject<App::Origin>();
    auto datum = _doc->addObject<Part::DatumLine>();
    datum->Placement.setValue(
        Base::Placement(Base::Vector3d(), Base::Rotation(Base::Vector3d(0, 1, 0), std::numbers::pi / 4))
    );

    EXPECT_TRUE(lineShapeDirection(origin->getX()).IsEqual(gp::DX(), Precision::Angular()));
    EXPECT_TRUE(lineShapeDirection(datum).IsEqual(gp_Dir(1, 0, 1), Precision::Angular()));
    EXPECT_TRUE(lineShapeDirection(origin->getY()).IsEqual(gp::DY(), Precision::Angular()));
    EXPECT_TRUE(lineShapeDirection(origin->getZ()).IsEqual(gp::DZ(), Precision::Angular()));
}
