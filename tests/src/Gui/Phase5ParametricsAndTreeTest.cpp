// SPDX-License-Identifier: LGPL-2.1-or-later

#include <algorithm>
#include <memory>
#include <string>

#include <gtest/gtest.h>

#include <App/Application.h>
#include <App/Document.h>
#include <App/DocumentObjectGroup.h>
#include <App/Expression.h>
#include <App/FeatureTest.h>
#include <App/ObjectIdentifier.h>
#include <App/Origin.h>
#include <App/VarSet.h>
#include <Gui/QuickVariablePanel.h>
#include <Gui/Tree.h>

#include <src/App/InitApplication.h>

namespace
{

bool containsObject(
    const std::vector<App::DocumentObject*>& objects,
    const App::DocumentObject* target
)
{
    return std::find(objects.begin(), objects.end(), target) != objects.end();
}

class Phase5ParametricsAndTreeTest: public ::testing::Test
{
protected:
    static void SetUpTestSuite()
    {
        tests::initApplication();
    }

    void SetUp() override
    {
        App::DocumentInitFlags flags;
        flags.createView = false;
        _docName = App::GetApplication().getUniqueDocumentName("phase5_tree_test");
        _doc = App::GetApplication().newDocument(_docName.c_str(), "testUser", flags);
    }

    void TearDown() override
    {
        if (App::GetApplication().getDocument(_docName.c_str())) {
            App::GetApplication().closeDocument(_docName.c_str());
        }
    }

    std::string _docName;
    App::Document* _doc {};
};

TEST_F(Phase5ParametricsAndTreeTest, CollectReferenceLinksHandlesNullSafety)
{
    const auto links = Gui::TreeWidget::collectReferenceLinks(nullptr);
    EXPECT_TRUE(links.parents.empty());
    EXPECT_TRUE(links.children.empty());
}

TEST_F(Phase5ParametricsAndTreeTest, CollectReferenceLinksIncludesParentsChildrenAndVarSetAndExcludesContainers)
{
    ASSERT_NE(_doc, nullptr);

    auto* group = static_cast<App::DocumentObjectGroup*>(
        _doc->addObject("App::DocumentObjectGroup", "ContainerGroup")
    );
    auto* origin = _doc->addObject("App::Origin", "Origin");
    auto* objA = static_cast<App::FeatureTest*>(_doc->addObject("App::FeatureTest", "ObjA"));
    auto* objB = static_cast<App::FeatureTest*>(_doc->addObject("App::FeatureTest", "ObjB"));
    auto* objC = static_cast<App::FeatureTest*>(_doc->addObject("App::FeatureTest", "ObjC"));
    ASSERT_NE(group, nullptr);
    ASSERT_NE(origin, nullptr);
    ASSERT_NE(objA, nullptr);
    ASSERT_NE(objB, nullptr);
    ASSERT_NE(objC, nullptr);

    QString err;
    ASSERT_TRUE(Gui::QuickVariablePanel::addVariable(
        _doc,
        QStringLiteral("wall_thickness"),
        QStringLiteral("8 mm"),
        Gui::QuickVariablePanel::VariableKind::Length,
        &err
    ));
    App::VarSet* varSet = Gui::QuickVariablePanel::findOrCreateVarSet(_doc);
    ASSERT_NE(varSet, nullptr);

    // Pure container ownership should not pollute Parent/Child reference arrows
    group->addObject(objA);
    group->addObject(objB);
    group->addObject(objC);

    // Real dependency graph: ObjA -> ObjB -> ObjC, plus Variables.wall_thickness -> ObjB
    objB->Link.setValue(objA);
    objB->Source1.setValue(origin);  // Origin should be filtered out
    objC->Link.setValue(objB);

    App::ObjectIdentifier distPath(objB->Distance);
    std::shared_ptr<App::Expression> expr(
        App::Expression::parse(objB, "Variables.wall_thickness")
    );
    objB->setExpression(distPath, expr);
    _doc->recompute();

    const auto linksB = Gui::TreeWidget::collectReferenceLinks(objB);
    EXPECT_TRUE(containsObject(linksB.parents, objA));
    EXPECT_TRUE(containsObject(linksB.parents, varSet));
    EXPECT_FALSE(containsObject(linksB.parents, group));
    EXPECT_FALSE(containsObject(linksB.parents, origin));
    EXPECT_FALSE(containsObject(linksB.parents, objB));

    EXPECT_TRUE(containsObject(linksB.children, objC));
    EXPECT_FALSE(containsObject(linksB.children, group));
    EXPECT_FALSE(containsObject(linksB.children, origin));
    EXPECT_FALSE(containsObject(linksB.children, objB));

    const auto linksVar = Gui::TreeWidget::collectReferenceLinks(varSet);
    EXPECT_TRUE(linksVar.parents.empty());
    EXPECT_TRUE(containsObject(linksVar.children, objB));
}

}  // namespace
