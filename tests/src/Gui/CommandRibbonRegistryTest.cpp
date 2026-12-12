// SPDX-License-Identifier: LGPL-2.1-or-later

#include <gtest/gtest.h>

#include <Gui/CommandRibbon/CommandRibbonRegistry.h>

namespace
{

class CommandRibbonRegistryTest: public ::testing::Test
{
protected:
    void SetUp() override
    {
        auto& reg = Gui::CommandRibbonRegistry::instance();
        reg.clear();
        reg.registerDefaultContexts();
    }

    void TearDown() override
    {
        auto& reg = Gui::CommandRibbonRegistry::instance();
        reg.clear();
        reg.registerDefaultContexts();
    }
};

TEST_F(CommandRibbonRegistryTest, resolvesUnifiedAdaptedWorkbenchTabsInWorkflowOrder)
{
    const auto& reg = Gui::CommandRibbonRegistry::instance();

    const std::vector<std::string> expectedOrder = {
        "part_features",
        "sketch_tools",
        "reference_geometry",
        "assembly_tools",
        "fem_analysis",
        "drawing_entry",
        "evaluate_tools",
    };

    for (const auto& [wbName, expectedDefault] : std::vector<std::pair<std::string, std::string>> {
             {"PartDesignWorkbench", "part_features"},
             {"SketcherWorkbench", "sketch_tools"},
             {"AssemblyWorkbench", "assembly_tools"},
         }) {
        EXPECT_TRUE(reg.hasContext(wbName));
        const auto tabs = reg.resolveTabsForContext(wbName);
        ASSERT_EQ(tabs.size(), expectedOrder.size());
        for (std::size_t i = 0; i < expectedOrder.size(); ++i) {
            EXPECT_EQ(tabs[i].id, expectedOrder[i]);
        }
        EXPECT_EQ(reg.resolveActiveTabId(wbName), expectedDefault);
    }

    // Entering FemWorkbench expands the FEM slot in-place into FEM | Fluids | Topology
    const std::vector<std::string> expectedFemOrder = {
        "part_features",
        "sketch_tools",
        "reference_geometry",
        "assembly_tools",
        "fem_analysis",
        "fem_fluids",
        "fem_topology",
        "drawing_entry",
        "evaluate_tools",
    };
    EXPECT_TRUE(reg.hasContext("FemWorkbench"));
    const auto femTabs = reg.resolveTabsForContext("FemWorkbench");
    ASSERT_EQ(femTabs.size(), expectedFemOrder.size());
    for (std::size_t i = 0; i < expectedFemOrder.size(); ++i) {
        EXPECT_EQ(femTabs[i].id, expectedFemOrder[i]);
    }
    EXPECT_EQ(reg.resolveActiveTabId("FemWorkbench"), "fem_analysis");

    const auto* femTab = reg.findTab("fem_analysis");
    ASSERT_NE(femTab, nullptr);
    EXPECT_EQ(femTab->title, "FEM");
    EXPECT_EQ(femTab->workbenchName, "FemWorkbench");
    ASSERT_EQ(femTab->groups.size(), 5U);
    EXPECT_EQ(femTab->groups[0].id, "fem_study");
    EXPECT_EQ(femTab->groups[1].id, "fem_loads");
    EXPECT_EQ(femTab->groups[2].id, "fem_mesh");
    EXPECT_EQ(femTab->groups[3].id, "fem_solve");
    EXPECT_EQ(femTab->groups[4].id, "fem_results");

    const auto* fluidsTab = reg.findTab("fem_fluids");
    ASSERT_NE(fluidsTab, nullptr);
    EXPECT_EQ(fluidsTab->title, "Fluids");
    EXPECT_EQ(fluidsTab->workbenchName, "FemWorkbench");
    ASSERT_EQ(fluidsTab->groups.size(), 5U);

    const auto* topoTab = reg.findTab("fem_topology");
    ASSERT_NE(topoTab, nullptr);
    EXPECT_EQ(topoTab->title, "Topology");
    EXPECT_EQ(topoTab->workbenchName, "FemWorkbench");
    ASSERT_EQ(topoTab->groups.size(), 3U);
}

TEST_F(CommandRibbonRegistryTest, identifiesAdaptedVsDropdownWorkbenches)
{
    const auto& reg = Gui::CommandRibbonRegistry::instance();

    EXPECT_TRUE(reg.isAdaptedWorkbench("PartDesignWorkbench"));
    EXPECT_TRUE(reg.isAdaptedWorkbench("SketcherWorkbench"));
    EXPECT_TRUE(reg.isAdaptedWorkbench("AssemblyWorkbench"));
    EXPECT_TRUE(reg.isAdaptedWorkbench("FemWorkbench"));
    EXPECT_TRUE(reg.isAdaptedWorkbench("DrawingWorkbench"));

    EXPECT_FALSE(reg.isAdaptedWorkbench("DraftWorkbench"));
    EXPECT_FALSE(reg.isAdaptedWorkbench("BIMWorkbench"));
    EXPECT_FALSE(reg.isAdaptedWorkbench("CAMWorkbench"));
    EXPECT_FALSE(reg.isAdaptedWorkbench("PartWorkbench"));
    EXPECT_FALSE(reg.isAdaptedWorkbench("TechDrawWorkbench"));
    EXPECT_FALSE(reg.isAdaptedWorkbench("NoneWorkbench"));
}

TEST_F(CommandRibbonRegistryTest, autoSwitchesToSketchTabDuringSketchEdit)
{
    const auto& reg = Gui::CommandRibbonRegistry::instance();

    EXPECT_EQ(reg.resolveActiveTabId("PartDesignWorkbench", true, false), "sketch_tools");
    EXPECT_EQ(reg.resolveActiveTabId("AssemblyWorkbench", true, false), "sketch_tools");
    EXPECT_EQ(reg.resolveActiveTabId("FemWorkbench", true, false), "sketch_tools");

    // Sketch tab stays at its stable slot (index 1) without reordering the strip.
    const auto asmTabs = reg.resolveTabsForContext("AssemblyWorkbench", true, false);
    ASSERT_EQ(asmTabs.size(), 7U);
    EXPECT_EQ(asmTabs[1].id, "sketch_tools");
}

TEST_F(CommandRibbonRegistryTest, autoSwitchesToDrawingContextForDrawingViews)
{
    const auto& reg = Gui::CommandRibbonRegistry::instance();

    const auto tabs = reg.resolveTabsForContext("PartDesignWorkbench", false, true);
    ASSERT_EQ(tabs.size(), 8U);
    EXPECT_EQ(tabs[0].id, "part_features");
    EXPECT_EQ(tabs[3].id, "assembly_tools");
    EXPECT_EQ(tabs[4].id, "fem_analysis");
    EXPECT_EQ(tabs[5].id, "drawing_views");
    EXPECT_EQ(tabs[6].id, "drawing_annotations");
    EXPECT_EQ(reg.resolveActiveTabId("PartDesignWorkbench", false, true), "drawing_views");
}

TEST_F(CommandRibbonRegistryTest, allowsModuleOverrideForDrawingWorkbenchContext)
{
    auto& reg = Gui::CommandRibbonRegistry::instance();

    reg.registerTab(Gui::RibbonTabDef {
        .id = "modern_drawing_views",
        .title = "View Layout",
        .workbenchName = "DrawingWorkbench",
        .groups = {},
    });
    reg.registerContext(Gui::RibbonContextDef {
        .id = "modern_drawing_context",
        .matchWorkbench = "DrawingWorkbench",
        .tabIds = {"part_features", "assembly_tools", "fem_analysis", "modern_drawing_views"},
        .defaultTabId = "modern_drawing_views",
    });

    EXPECT_TRUE(reg.hasContext("DrawingWorkbench"));
    const auto tabs = reg.resolveTabsForContext("PartDesignWorkbench", false, true);
    ASSERT_EQ(tabs.size(), 4U);
    EXPECT_EQ(tabs[0].id, "part_features");
    EXPECT_EQ(tabs[3].id, "modern_drawing_views");
    EXPECT_EQ(reg.resolveActiveTabId("PartDesignWorkbench", false, true), "modern_drawing_views");
}

TEST_F(CommandRibbonRegistryTest, returnsEmptyTabsForUnregisteredWorkbench)
{
    const auto& reg = Gui::CommandRibbonRegistry::instance();

    EXPECT_FALSE(reg.hasContext("CustomAddonWorkbench"));
    EXPECT_TRUE(reg.resolveTabsForContext("CustomAddonWorkbench").empty());
    EXPECT_TRUE(reg.resolveActiveTabId("CustomAddonWorkbench").empty());
}

}  // namespace
