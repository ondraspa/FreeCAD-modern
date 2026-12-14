// SPDX-License-Identifier: LGPL-2.1-or-later

#include <QAction>
#include <QDialogButtonBox>
#include <QLabel>
#include <QLineEdit>
#include <QPushButton>
#include <QSignalSpy>
#include <QTemporaryDir>
#include <QTest>
#include <QToolButton>
#include <QWidget>

#include <App/Application.h>
#include <App/Document.h>
#include <App/FeatureTest.h>
#include <App/PropertyUnits.h>
#include <App/VarSet.h>

#include <Gui/CommandRibbon/CommandRibbonBar.h>
#include <Gui/CommandRibbon/CommandRibbonRegistry.h>
#include <Gui/CommandRibbon/CommandSearchPopup.h>
#include <Gui/ExpressionCompleter.h>
#include <Gui/QuickConfigurationPanel.h>
#include <Gui/QuickVariablePanel.h>
#include <cmath>
#include <Gui/ViewportOverlays/AppearanceSwatchPanel.h>
#include <Gui/ViewportOverlays/ConfirmationCorner.h>
#include <Gui/ViewportOverlays/ContextActionRegistry.h>
#include <Gui/ViewportOverlays/ContextMiniToolbar.h>
#include <Gui/ViewportOverlays/ErrorAssistantBanner.h>
#include <Gui/ViewportOverlays/HeadsUpViewBar.h>
#include <Gui/ViewportOverlays/IsolateOverlayBar.h>
#include <Gui/ViewportOverlays/LiveSectionOverlay.h>
#include <Gui/ViewportOverlays/MouseGestureWheel.h>
#include <Gui/ViewportOverlays/QuickMeasureHud.h>
#include <Gui/ViewportOverlays/SectionMeshSlicer.h>
#include <Gui/ViewportOverlays/SelectionBreadcrumbs.h>
#include <Gui/ViewportOverlays/SelectionFilterBar.h>
#include <Gui/ViewportOverlays/ShortcutBarPopup.h>
#include <Gui/ViewportOverlays/ViewOrientationPopover.h>

#include <src/App/InitApplication.h>

// NOLINTBEGIN(readability-magic-numbers)

class testModernUiShell: public QObject
{
    Q_OBJECT

private Q_SLOTS:
    void initTestCase()
    {
        tests::initApplication();
    }

    void testCommandRibbonBarContextAndCollapse()
    {
        Gui::CommandRibbonBar ribbon;
        ribbon.refreshContext("PartDesignWorkbench", false, false);

        const auto tabs = ribbon.visibleTabIds();
        QCOMPARE(static_cast<int>(tabs.size()), 7);
        QCOMPARE(tabs[0], std::string("part_features"));
        QCOMPARE(tabs[1], std::string("sketch_tools"));
        QCOMPARE(tabs[2], std::string("reference_geometry"));
        QCOMPARE(tabs[3], std::string("assembly_tools"));
        QCOMPARE(tabs[4], std::string("fem_analysis"));
        QCOMPARE(tabs[5], std::string("drawing_entry"));
        QCOMPARE(tabs[6], std::string("evaluate_tools"));
        QCOMPARE(ribbon.activeTabId(), std::string("part_features"));

        QVERIFY(ribbon.selectTabById("fem_analysis"));
        QCOMPARE(ribbon.activeTabId(), std::string("fem_analysis"));

        QVERIFY(ribbon.selectTabById("evaluate_tools"));
        QCOMPARE(ribbon.activeTabId(), std::string("evaluate_tools"));

        // FemWorkbench expands FEM slot in-place into FEM | Fluids | Topology
        ribbon.refreshContext("FemWorkbench", false, false);
        const auto femTabs = ribbon.visibleTabIds();
        QCOMPARE(static_cast<int>(femTabs.size()), 9);
        QCOMPARE(femTabs[4], std::string("fem_analysis"));
        QCOMPARE(femTabs[5], std::string("fem_fluids"));
        QCOMPARE(femTabs[6], std::string("fem_topology"));
        QCOMPARE(ribbon.activeTabId(), std::string("fem_analysis"));

        // Auto-switch to sketch tab during sketch edit
        ribbon.refreshContext("PartDesignWorkbench", true, false);
        QCOMPARE(ribbon.activeTabId(), std::string("sketch_tools"));

        // Non-adapted workbench keeps adapted workflow tabs visible and adds a temporary active tab
        ribbon.refreshContext("DraftWorkbench", false, false);
        const auto draftTabs = ribbon.visibleTabIds();
        QCOMPARE(static_cast<int>(draftTabs.size()), 8);
        QCOMPARE(draftTabs[0], std::string("part_features"));
        QCOMPARE(draftTabs[3], std::string("assembly_tools"));
        QCOMPARE(draftTabs[4], std::string("fem_analysis"));
        QCOMPARE(draftTabs[5], std::string("drawing_entry"));
        QCOMPARE(draftTabs[6], std::string("fallback_DraftWorkbench"));
        QCOMPARE(draftTabs[7], std::string("evaluate_tools"));
        QCOMPARE(ribbon.activeTabId(), std::string("fallback_DraftWorkbench"));

        // Collapse / expand state
        QSignalSpy collapseSpy(&ribbon, &Gui::CommandRibbonBar::collapsedChanged);
        ribbon.setCollapsed(true);
        QVERIFY(ribbon.isCollapsed());
        ribbon.setCollapsed(false);
        QVERIFY(!ribbon.isCollapsed());
        QVERIFY(collapseSpy.count() >= 1);
    }

    void testConfirmationCornerButtonsAndSignals()
    {
        QWidget host;
        host.resize(800, 600);
        host.show();

        Gui::ConfirmationCorner corner(&host);
        QVERIFY(corner.isHidden());

        QSignalSpy acceptSpy(&corner, &Gui::ConfirmationCorner::accepted);
        QSignalSpy rejectSpy(&corner, &Gui::ConfirmationCorner::rejected);

        corner.configureButtons(QDialogButtonBox::Ok | QDialogButtonBox::Cancel);
        QVERIFY(!corner.isHidden());
        QVERIFY(corner.isAcceptVisible());
        QVERIFY(corner.isRejectVisible());

        corner.updateGeometryInRect(host.rect(), false);
        const int yNoCube = corner.y();
        corner.updateGeometryInRect(host.rect(), true);
        const int yWithCube = corner.y();
        QVERIFY(yWithCube > yNoCube);

        auto* acceptBtn = corner.findChild<QToolButton*>(QStringLiteral("confirmationCornerAccept"));
        auto* rejectBtn = corner.findChild<QToolButton*>(QStringLiteral("confirmationCornerReject"));
        QVERIFY(acceptBtn != nullptr);
        QVERIFY(rejectBtn != nullptr);

        acceptBtn->click();
        rejectBtn->click();
        QCOMPARE(acceptSpy.count(), 1);
        QCOMPARE(rejectSpy.count(), 1);

        // Close-only mode (like Sketcher edit) hides reject button
        corner.configureButtons(QDialogButtonBox::Close);
        QVERIFY(corner.isAcceptVisible());
        QVERIFY(!corner.isRejectVisible());

        corner.setActiveDialog(nullptr);
        QVERIFY(corner.isHidden());
    }

    void testHeadsUpViewBarModesAndBadge()
    {
        QWidget host;
        host.resize(1000, 700);
        host.show();

        Gui::HeadsUpViewBar bar(&host);
        QCOMPARE(bar.mode(), Gui::HeadsUpViewBar::Mode::Hidden);
        QVERIFY(bar.isHidden());

        auto* badge = new QLabel(QStringLiteral("Update Drawing"));
        bar.setBadgeWidget(badge);
        bar.setMode(Gui::HeadsUpViewBar::Mode::Drawing2D);
        QCOMPARE(bar.mode(), Gui::HeadsUpViewBar::Mode::Drawing2D);
        QVERIFY(!bar.isHidden());

        bar.updateGeometryInRect(host.rect());
        QVERIFY(bar.x() > 0);
        QVERIFY(bar.x() < host.width());

        bar.setMode(Gui::HeadsUpViewBar::Mode::Hidden);
        QVERIFY(bar.isHidden());
    }

    void testContextMiniToolbarShowAndAutoDismiss()
    {
        Gui::ContextMiniToolbar mini;
        QAction act1(QStringLiteral("Fillet"));
        QAction act2(QStringLiteral("Chamfer"));

        QVERIFY(mini.showForActions({&act1, &act2}, QPoint(300, 300)));
        QCOMPARE(mini.actionCount(), 2);
        QVERIFY(mini.isVisible());

        act1.trigger();
        QVERIFY(!mini.isVisible());

        QVERIFY(!mini.showForActions({}, QPoint(300, 300)));
        QVERIFY(!mini.isVisible());
    }

    void testShortcutBarPopupGridAndEscapeDismiss()
    {
        Gui::ShortcutBarPopup popup;
        QAction a1(QStringLiteral("Line"));
        QAction a2(QStringLiteral("Circle"));
        QAction a3(QStringLiteral("Arc"));
        QAction a4(QStringLiteral("Rect"));
        QAction a5(QStringLiteral("Dim"));

        QVERIFY(popup.showForActions(
            QStringLiteral("Sketch Shortcuts"),
            {&a1, &a2, &a3, &a4, &a5},
            QPoint(400, 300)
        ));
        QCOMPARE(popup.actionCount(), 5);
        QCOMPARE(popup.headerText(), QStringLiteral("Sketch Shortcuts"));
        QVERIFY(popup.isVisible());

        // Inline fuzzy search filters available actions and invokes top match on Enter/trigger
        int circleHits = 0;
        QObject::connect(&a2, &QAction::triggered, &popup, [&circleHits]() { ++circleHits; });
        popup.setSearchQuery(QStringLiteral("cir"));
        const auto matches = popup.visibleSearchCommands();
        QVERIFY(!matches.empty());
        QCOMPARE(matches.front(), std::string("Circle"));
        const std::string triggered = popup.triggerCurrentSearchMatch();
        QCOMPARE(triggered, std::string("Circle"));
        QCOMPARE(circleHits, 1);
        QVERIFY(!popup.isVisible());

        // Re-open and verify Escape dismisses cleanly
        QVERIFY(popup.showForActions(
            QStringLiteral("Sketch Shortcuts"),
            {&a1, &a2, &a3, &a4, &a5},
            QPoint(400, 300)
        ));
        QTest::keyClick(&popup, Qt::Key_Escape);
        QVERIFY(!popup.isVisible());
    }

    void testSelectionBreadcrumbsLifecycleAndClick()
    {
        QWidget host;
        host.resize(1000, 700);
        host.show();

        Gui::SelectionBreadcrumbs crumbs(&host);
        QVERIFY(crumbs.isHidden());
        QCOMPARE(crumbs.nodeCount(), 0);

        std::string clickedDoc;
        std::string clickedObj;
        std::string clickedSub;
        QObject::connect(
            &crumbs,
            &Gui::SelectionBreadcrumbs::nodeClicked,
            &crumbs,
            [&](const std::string& d, const std::string& o, const std::string& s) {
                clickedDoc = d;
                clickedObj = o;
                clickedSub = s;
            }
        );

        std::vector<Gui::BreadcrumbNode> nodes = {
            Gui::BreadcrumbNode {
                .label = QStringLiteral("Body"),
                .icon = {},
                .documentName = "PartDoc",
                .objectName = "Body",
                .subElement = {},
                .isSelected = false,
            },
            Gui::BreadcrumbNode {
                .label = QStringLiteral("Pad"),
                .icon = {},
                .documentName = "PartDoc",
                .objectName = "Pad",
                .subElement = {},
                .isSelected = false,
            },
            Gui::BreadcrumbNode {
                .label = QStringLiteral("Face6"),
                .icon = {},
                .documentName = "PartDoc",
                .objectName = "Pad",
                .subElement = "Face6",
                .isSelected = true,
            },
        };

        crumbs.setBreadcrumbs(nodes);
        QVERIFY(!crumbs.isHidden());
        QCOMPARE(crumbs.nodeCount(), 3);

        crumbs.updateGeometryInRect(host.rect());
        QCOMPARE(crumbs.x(), 12);
        QCOMPARE(crumbs.y(), 12);

        // Summon near cursor ('D' key) and verify clamping inside host rect
        crumbs.moveNearPointInRect(QPoint(420, 320), host.rect());
        QVERIFY(crumbs.isPinnedNearCursor());
        QVERIFY(crumbs.x() > 100);
        QVERIFY(host.rect().contains(crumbs.geometry()));

        auto buttons = crumbs.findChildren<QToolButton*>(QStringLiteral("breadcrumbNode"));
        QCOMPARE(buttons.size(), 3);
        QVERIFY(!buttons[0]->property("activeNode").toBool());
        QVERIFY(buttons[2]->property("activeNode").toBool());

        buttons[1]->click();
        QCOMPARE(clickedDoc, std::string("PartDoc"));
        QCOMPARE(clickedObj, std::string("Pad"));
        QVERIFY(clickedSub.empty());

        crumbs.clear();
        QVERIFY(crumbs.isHidden());
        QCOMPARE(crumbs.nodeCount(), 0);
        QVERIFY(!crumbs.isPinnedNearCursor());
    }

    void testMouseGestureWheelSectorsAndLifecycle()
    {
        // Dead-zone cancels gesture
        QCOMPARE(Gui::MouseGestureWheel::sectorIndexForDelta(QPoint(0, 0), 4), -1);
        QCOMPARE(Gui::MouseGestureWheel::sectorIndexForDelta(QPoint(10, -10), 4), -1);

        // 4-sector cardinal directions (clockwise from North)
        QCOMPARE(Gui::MouseGestureWheel::sectorIndexForDelta(QPoint(0, -60), 4), 0);
        QCOMPARE(Gui::MouseGestureWheel::sectorIndexForDelta(QPoint(60, 0), 4), 1);
        QCOMPARE(Gui::MouseGestureWheel::sectorIndexForDelta(QPoint(0, 60), 4), 2);
        QCOMPARE(Gui::MouseGestureWheel::sectorIndexForDelta(QPoint(-60, 0), 4), 3);

        // 8-sector diagonals
        QCOMPARE(Gui::MouseGestureWheel::sectorIndexForDelta(QPoint(50, -50), 8), 1);
        QCOMPARE(Gui::MouseGestureWheel::sectorIndexForDelta(QPoint(50, 50), 8), 3);
        QCOMPARE(Gui::MouseGestureWheel::sectorIndexForDelta(QPoint(-50, 50), 8), 5);
        QCOMPARE(Gui::MouseGestureWheel::sectorIndexForDelta(QPoint(-50, -50), 8), 7);

        // Context defaults
        const auto partCmds = Gui::MouseGestureWheel::defaultCommandsForContext("Part", 4);
        QCOMPARE(static_cast<int>(partCmds.size()), 4);
        QCOMPARE(partCmds[0], std::string("Std_ViewTop"));

        const auto sketchCmds = Gui::MouseGestureWheel::defaultCommandsForContext("Sketch", 4);
        QCOMPARE(static_cast<int>(sketchCmds.size()), 4);
        QCOMPARE(sketchCmds[0], std::string("Sketcher_CreateLine"));

        const auto drwCmds = Gui::MouseGestureWheel::defaultCommandsForContext("Drawing", 4);
        QCOMPARE(static_cast<int>(drwCmds.size()), 4);
        QCOMPARE(drwCmds[0], std::string("Drawing_SmartDimension"));

        const auto asmCmds = Gui::MouseGestureWheel::defaultCommandsForContext("Assembly", 4);
        QCOMPARE(static_cast<int>(asmCmds.size()), 4);
        QCOMPARE(asmCmds[0], std::string("Assembly_SmartMate"));
        QCOMPARE(asmCmds[3], std::string("Assembly_InterferenceDetection"));

        // Interactive begin -> drag -> finish lifecycle
        Gui::MouseGestureWheel wheel;
        wheel.beginGesture(QPoint(400, 300), partCmds);
        QVERIFY(wheel.isGestureActive());
        QCOMPARE(wheel.sectorCount(), 4);

        wheel.updateCursor(QPoint(460, 300));
        QCOMPARE(wheel.activeSector(), 1);

        const std::string chosen = wheel.finishGesture(QPoint(460, 300));
        QCOMPARE(chosen, std::string("Std_ViewRight"));
        QVERIFY(!wheel.isGestureActive());
        QVERIFY(wheel.isHidden());

        // Cancel returns empty and hides cleanly
        wheel.beginGesture(QPoint(400, 300), sketchCmds);
        QVERIFY(wheel.isGestureActive());
        wheel.cancelGesture();
        QVERIFY(!wheel.isGestureActive());
        QVERIFY(wheel.isHidden());
    }

    void testCommandRibbonHotStyleChangeRelayout()
    {
        Gui::CommandRibbonBar ribbon;
        ribbon.refreshContext("PartDesignWorkbench", false, false);
        QCOMPARE(ribbon.activeTabId(), std::string("part_features"));

        QEvent styleEv(QEvent::StyleChange);
        QCoreApplication::sendEvent(&ribbon, &styleEv);
        QCoreApplication::processEvents();

        QCOMPARE(ribbon.activeTabId(), std::string("part_features"));
        QCOMPARE(static_cast<int>(ribbon.visibleTabIds().size()), 7);

        // Compact ribbon search button emits searchRequested cleanly
        QVERIFY(ribbon.searchButton() != nullptr);
        QSignalSpy searchSpy(&ribbon, &Gui::CommandRibbonBar::searchRequested);
        ribbon.searchButton()->click();
        QCOMPARE(searchSpy.count(), 1);
    }

    void testCommandSearchFuzzyAndAliases()
    {
        std::vector<Gui::CommandSearchEntry> entries = {
            {"PartDesign_Pad", QStringLiteral("Pad"), QStringLiteral("PartDesign"), {}, {}, {}, true},
            {"PartDesign_Pocket", QStringLiteral("Pocket"), QStringLiteral("PartDesign"), {}, {}, {}, true},
            {"PartDesign_Fillet", QStringLiteral("Fillet"), QStringLiteral("PartDesign"), {}, {}, {}, false},
            {"Std_ClarifySelection", QStringLiteral("Select Other / Clarify Selection"), QStringLiteral("View"), {}, {}, {}, true},
            {"Std_IsolateSelection", QStringLiteral("Isolate"), QStringLiteral("View"), {}, {}, {}, true},
        };

        // CAD synonym aliases ("extrude" -> PartDesign_Pad, "cut" -> PartDesign_Pocket)
        const auto extrudeHits = Gui::CommandSearchPopup::rankEntries(entries, QStringLiteral("extrude"));
        QVERIFY(!extrudeHits.empty());
        QCOMPARE(extrudeHits.front().commandName, std::string("PartDesign_Pad"));

        const auto cutHits = Gui::CommandSearchPopup::rankEntries(entries, QStringLiteral("extruded cut"));
        QVERIFY(!cutHits.empty());
        QCOMPARE(cutHits.front().commandName, std::string("PartDesign_Pocket"));

        const auto selOtherHits = Gui::CommandSearchPopup::rankEntries(entries, QStringLiteral("select other"));
        QVERIFY(!selOtherHits.empty());
        QCOMPARE(selOtherHits.front().commandName, std::string("Std_ClarifySelection"));

        // Interactive popup filtering + Enter execution signal
        Gui::CommandSearchPopup popup;
        popup.setEntriesForTesting(entries);
        QSignalSpy execSpy(&popup, &Gui::CommandSearchPopup::commandExecuted);
        popup.setQueryText(QStringLiteral("isol"));
        const auto visible = popup.visibleCommandNames();
        QVERIFY(!visible.empty());
        QCOMPARE(visible.front(), std::string("Std_IsolateSelection"));
        QCOMPARE(popup.triggerCurrentSelection(), std::string("Std_IsolateSelection"));
        QCOMPARE(execSpy.count(), 1);
        QCOMPARE(execSpy.at(0).at(0).toString(), QStringLiteral("Std_IsolateSelection"));
    }

    void testQuickMeasureHudCopyAndExpand()
    {
        QCOMPARE(Gui::QuickMeasureHud::extractCopyValue(QStringLiteral("Diameter: 16.00 mm")), QStringLiteral("16.00 mm"));
        QCOMPARE(Gui::QuickMeasureHud::extractCopyValue(QStringLiteral("ΔX: 24.50 mm")), QStringLiteral("24.50 mm"));

        QWidget host;
        host.resize(1000, 700);
        Gui::QuickMeasureHud hud(&host);
        QVERIFY(hud.isHidden());

        hud.setMeasurement(
            QStringLiteral("Area: 703.72 mm², Diameter: 16.00 mm"),
            {QStringLiteral("ΔX: 16.00 mm"), QStringLiteral("ΔY: 16.00 mm"), QStringLiteral("ΔZ: 0.00 mm")}
        );
        hud.updateGeometryInRect(QRect(0, 0, 1000, 700));
        QVERIFY(!hud.isHidden());
        QVERIFY(hud.geometry().right() <= 1000);
        QVERIFY(hud.geometry().bottom() <= 700);

        // Expand / collapse ΔX/ΔY/ΔZ details
        QVERIFY(!hud.isExpanded());
        hud.setExpanded(true);
        QVERIFY(hud.isExpanded());

        // Click first chip -> emits valueCopied with stripped metric value
        QSignalSpy copySpy(&hud, &Gui::QuickMeasureHud::valueCopied);
        auto* firstChip = hud.findChild<QToolButton*>(QStringLiteral("quickMeasureChip"));
        QVERIFY(firstChip != nullptr);
        firstChip->click();
        QCOMPARE(copySpy.count(), 1);
        QCOMPARE(copySpy.at(0).at(0).toString(), QStringLiteral("703.72 mm²"));

        // Clearing measurement hides cleanly
        hud.clearMeasurement();
        QVERIFY(hud.isHidden());
        QVERIFY(!hud.isExpanded());
    }

    void testIsolateOverlayBarLifecycle()
    {
        QWidget host;
        host.resize(1000, 700);
        Gui::IsolateOverlayBar bar(&host);
        QVERIFY(bar.isHidden());

        QSignalSpy modeSpy(&bar, &Gui::IsolateOverlayBar::contextModeChanged);
        QSignalSpy exitSpy(&bar, &Gui::IsolateOverlayBar::exitRequested);

        bar.showIsolating(2, Gui::IsolateOverlayBar::ContextMode::Hidden);
        bar.updateGeometryInRect(QRect(0, 0, 1000, 700), 44);
        QVERIFY(!bar.isHidden());
        QCOMPARE(bar.isolatedCount(), 2);
        QCOMPARE(bar.contextMode(), Gui::IsolateOverlayBar::ContextMode::Hidden);

        auto* transBtn = bar.findChild<QToolButton*>(QStringLiteral("isolateModeTransparent"));
        auto* exitBtn = bar.findChild<QToolButton*>(QStringLiteral("isolateExitButton"));
        QVERIFY(transBtn != nullptr);
        QVERIFY(exitBtn != nullptr);

        transBtn->click();
        QCOMPARE(bar.contextMode(), Gui::IsolateOverlayBar::ContextMode::Transparent);
        QCOMPARE(modeSpy.count(), 1);

        exitBtn->click();
        QCOMPARE(exitSpy.count(), 1);

        bar.dismiss();
        QVERIFY(bar.isHidden());
    }

    void testViewOrientationPopoverLifecycleAndShortcuts()
    {
        QWidget host;
        host.resize(1000, 700);
        host.show();

        Gui::ViewOrientationPopover popover(&host);
        QVERIFY(popover.isHidden());
        QCOMPARE(popover.orientationButtonCount(), 9);
        QCOMPARE(popover.quickActionButtonCount(), 3);

        const auto entries = Gui::ViewOrientationPopover::defaultOrientationEntries();
        QCOMPARE(static_cast<int>(entries.size()), 9);
        bool hasFront = false;
        bool hasRear = false;
        bool hasIso = false;
        for (const auto& entry : entries) {
            if (entry.commandName == "Std_ViewFront") {
                hasFront = true;
            }
            if (entry.commandName == "Std_ViewRear") {
                hasRear = true;
            }
            if (entry.commandName == "Std_ViewIsometric") {
                hasIso = true;
            }
        }
        QVERIFY(hasFront);
        QVERIFY(hasRear);
        QVERIFY(hasIso);

        QSignalSpy cmdSpy(&popover, &Gui::ViewOrientationPopover::commandTriggered);

        popover.showAt(QPoint(250, 250));
        QVERIFY(!popover.isHidden());

        // Keyboard shortcut '1' -> Front + auto-dismiss
        QTest::keyClick(&popover, Qt::Key_1);
        QCOMPARE(cmdSpy.count(), 1);
        QCOMPARE(cmdSpy.at(0).at(0).toString(), QStringLiteral("Std_ViewFront"));
        QVERIFY(popover.isHidden());

        // 'F' -> Fit All
        popover.showAt(QPoint(250, 250));
        QTest::keyClick(&popover, Qt::Key_F);
        QCOMPARE(cmdSpy.count(), 2);
        QCOMPARE(cmdSpy.at(1).at(0).toString(), QStringLiteral("Std_ViewFitAll"));
        QVERIFY(popover.isHidden());

        // 'N' -> Normal To (Std_AlignToSelection)
        popover.showAt(QPoint(250, 250));
        QTest::keyClick(&popover, Qt::Key_N);
        QCOMPARE(cmdSpy.count(), 3);
        QCOMPARE(cmdSpy.at(2).at(0).toString(), QStringLiteral("Std_AlignToSelection"));
        QVERIFY(popover.isHidden());

        // '0' -> Isometric
        popover.showAt(QPoint(250, 250));
        QTest::keyClick(&popover, Qt::Key_0);
        QCOMPARE(cmdSpy.count(), 4);
        QCOMPARE(cmdSpy.at(3).at(0).toString(), QStringLiteral("Std_ViewIsometric"));
        QVERIFY(popover.isHidden());

        // Escape dismisses without firing any command
        popover.showAt(QPoint(250, 250));
        QVERIFY(!popover.isHidden());
        QTest::keyClick(&popover, Qt::Key_Escape);
        QVERIFY(popover.isHidden());
        QCOMPARE(cmdSpy.count(), 4);
    }

    void testQuickVariablePanelUiAndVarSetRoundTrip()
    {
        // Name validation
        QVERIFY(Gui::QuickVariablePanel::isValidVariableName(QStringLiteral("wall_thickness")));
        QVERIFY(Gui::QuickVariablePanel::isValidVariableName(QStringLiteral("Height1")));
        QVERIFY(!Gui::QuickVariablePanel::isValidVariableName(QString()));
        QVERIFY(!Gui::QuickVariablePanel::isValidVariableName(QStringLiteral("1bad")));
        QVERIFY(!Gui::QuickVariablePanel::isValidVariableName(QStringLiteral("a-b")));
        QVERIFY(!Gui::QuickVariablePanel::isValidVariableName(QStringLiteral("Name")));
        QVERIFY(!Gui::QuickVariablePanel::isValidVariableName(QStringLiteral("Label")));
        QVERIFY(!Gui::QuickVariablePanel::isValidVariableName(QStringLiteral("Placement")));

        App::DocumentInitFlags flags;
        flags.createView = false;
        const std::string docName = App::GetApplication().getUniqueDocumentName("phase5_var_ui");
        App::Document* doc = App::GetApplication().newDocument(docName.c_str(), "test", flags);
        QVERIFY(doc != nullptr);

        Gui::QuickVariablePanel panel;
        QVERIFY(!panel.isExpanded());

        auto* toggleBtn = panel.findChild<QToolButton*>(QStringLiteral("quickVarToggleBtn"));
        auto* quickAddBtn = panel.findChild<QToolButton*>(QStringLiteral("quickVarAddBtn"));
        QVERIFY(toggleBtn != nullptr);
        QVERIFY(quickAddBtn != nullptr);

        toggleBtn->click();
        QVERIFY(panel.isExpanded());
        toggleBtn->click();
        QVERIFY(!panel.isExpanded());
        quickAddBtn->click();
        QVERIFY(panel.isExpanded());

        // Round-trip all 5 variable kinds onto native App::VarSet
        QString err;
        QVERIFY2(
            Gui::QuickVariablePanel::addVariable(
                doc,
                QStringLiteral("wall_thickness"),
                QStringLiteral("5 mm"),
                Gui::QuickVariablePanel::VariableKind::Length,
                &err
            ),
            qPrintable(err)
        );
        QVERIFY(Gui::QuickVariablePanel::addVariable(
            doc,
            QStringLiteral("draft_angle"),
            QStringLiteral("12 deg"),
            Gui::QuickVariablePanel::VariableKind::Angle,
            &err
        ));
        QVERIFY(Gui::QuickVariablePanel::addVariable(
            doc,
            QStringLiteral("bolt_count"),
            QStringLiteral("6"),
            Gui::QuickVariablePanel::VariableKind::Integer,
            &err
        ));
        QVERIFY(Gui::QuickVariablePanel::addVariable(
            doc,
            QStringLiteral("scale_factor"),
            QStringLiteral("1.5"),
            Gui::QuickVariablePanel::VariableKind::Float,
            &err
        ));
        QVERIFY(Gui::QuickVariablePanel::addVariable(
            doc,
            QStringLiteral("part_code"),
            QStringLiteral("REV-A"),
            Gui::QuickVariablePanel::VariableKind::String,
            &err
        ));

        // Duplicate name rejected
        QString dupErr;
        QVERIFY(!Gui::QuickVariablePanel::addVariable(
            doc,
            QStringLiteral("wall_thickness"),
            QStringLiteral("10 mm"),
            Gui::QuickVariablePanel::VariableKind::Length,
            &dupErr
        ));
        QVERIFY(!dupErr.isEmpty());

        const auto entries = Gui::QuickVariablePanel::collectVariables(doc);
        QCOMPARE(static_cast<int>(entries.size()), 5);

        App::VarSet* varSet = Gui::QuickVariablePanel::findOrCreateVarSet(doc);
        QVERIFY(varSet != nullptr);

        // Unit conversion on update ("2 in" -> 50.8 mm) + Undo check
        QVERIFY(Gui::QuickVariablePanel::updateVariableValue(
            varSet,
            QStringLiteral("wall_thickness"),
            QStringLiteral("2 in"),
            &err
        ));
        auto* lenProp = dynamic_cast<App::PropertyLength*>(varSet->getPropertyByName("wall_thickness"));
        QVERIFY(lenProp != nullptr);
        QVERIFY(std::abs(lenProp->getValue() - 50.8) < 1e-4);

        doc->undo();
        QVERIFY(std::abs(lenProp->getValue() - 5.0) < 1e-4);

        // Remove variable
        QVERIFY(Gui::QuickVariablePanel::removeVariable(varSet, QStringLiteral("part_code")));
        QCOMPARE(static_cast<int>(Gui::QuickVariablePanel::collectVariables(doc).size()), 4);

        panel.refreshNow();
        QCOMPARE(panel.variableCount(), 4);

        App::GetApplication().closeDocument(docName.c_str());
    }

    void testExpressionCompleterHashVariableAutocomplete()
    {
        App::DocumentInitFlags flags;
        flags.createView = false;
        const std::string docName = App::GetApplication().getUniqueDocumentName("phase5_hash_expr");
        App::Document* doc = App::GetApplication().newDocument(docName.c_str(), "test", flags);
        QVERIFY(doc != nullptr);

        QString err;
        QVERIFY(Gui::QuickVariablePanel::addVariable(
            doc,
            QStringLiteral("wall_thickness"),
            QStringLiteral("5 mm"),
            Gui::QuickVariablePanel::VariableKind::Length,
            &err
        ));
        QVERIFY(Gui::QuickVariablePanel::addVariable(
            doc,
            QStringLiteral("pocket_depth"),
            QStringLiteral("12 mm"),
            Gui::QuickVariablePanel::VariableKind::Length,
            &err
        ));

        auto* boxFeature = doc->addObject("App::FeatureTest", "BoxFeature");
        QVERIFY(boxFeature != nullptr);

        Gui::ExpressionLineEdit lineEdit;
        lineEdit.setDocumentObject(boxFeature);
        Gui::ExpressionCompleter* completer = lineEdit.getCompleter();
        QVERIFY(completer != nullptr);

        // Bare '#' lists all VarSet dynamic properties in current document
        completer->slotUpdate(QStringLiteral("#"), 1);
        auto* completionModel = completer->completionModel();
        QVERIFY(completionModel != nullptr);
        QCOMPARE(completionModel->rowCount(), 2);

        // Typing '#wall' inside an expression filters to wall_thickness and resolves to Variables.wall_thickness
        completer->slotUpdate(QStringLiteral("10 + #wall"), 10);
        QCOMPARE(completionModel->rowCount(), 1);
        const QModelIndex firstIdx = completionModel->index(0, 0);
        const QString displayText = completionModel->data(firstIdx, Qt::DisplayRole).toString();
        const QString editText = completionModel->data(firstIdx, Qt::UserRole).toString();
        QVERIFY(displayText.startsWith(QStringLiteral("#wall_thickness")));
        QVERIFY(displayText.contains(QStringLiteral("Variables.wall_thickness")));
        QCOMPARE(editText, QStringLiteral("Variables.wall_thickness"));
        QVERIFY(completer->setCurrentRow(0));
        QCOMPARE(completer->currentCompletion(), QStringLiteral("Variables.wall_thickness"));

        // Cross-document 'DocName#Obj' syntax must NOT be hijacked by '#' variable filter
        const QString crossDocPrefix = QString::fromUtf8(doc->getName()) + QStringLiteral("#Box");
        completer->slotUpdate(crossDocPrefix, crossDocPrefix.size());
        bool matchedHashVar = false;
        for (int r = 0; r < completionModel->rowCount(); ++r) {
            if (completionModel->data(completionModel->index(r, 0), Qt::DisplayRole)
                    .toString()
                    .startsWith(QLatin1Char('#'))) {
                matchedHashVar = true;
            }
        }
        QVERIFY(!matchedHashVar);

        App::GetApplication().closeDocument(docName.c_str());
    }

    void testSectionMeshSlicerCubeHollowAndTilted()
    {
        auto appendQuad = [](Gui::SectionMeshGroup& g,
                             const SbVec3f& p0,
                             const SbVec3f& p1,
                             const SbVec3f& p2,
                             const SbVec3f& p3) {
            g.triangles.push_back({p0, p1, p2});
            g.triangles.push_back({p0, p2, p3});
        };
        auto appendBox = [&appendQuad](Gui::SectionMeshGroup& g,
                                       float x0,
                                       float x1,
                                       float y0,
                                       float y1,
                                       float z0,
                                       float z1) {
            appendQuad(g, {x0, y0, z0}, {x0, y1, z0}, {x1, y1, z0}, {x1, y0, z0});  // -Z
            appendQuad(g, {x0, y0, z1}, {x1, y0, z1}, {x1, y1, z1}, {x0, y1, z1});  // +Z
            appendQuad(g, {x0, y0, z0}, {x1, y0, z0}, {x1, y0, z1}, {x0, y0, z1});  // -Y
            appendQuad(g, {x0, y1, z0}, {x0, y1, z1}, {x1, y1, z1}, {x1, y1, z0});  // +Y
            appendQuad(g, {x0, y0, z0}, {x0, y0, z1}, {x0, y1, z1}, {x0, y1, z0});  // -X
            appendQuad(g, {x1, y0, z0}, {x1, y1, z0}, {x1, y1, z1}, {x1, y0, z1});  // +X
        };
        auto calcCapArea = [](const Gui::SectionSliceResult& res) {
            double area = 0.0;
            for (std::size_t i = 0; i + 3 < res.capIndices.size(); i += 4) {
                const SbVec3f& a = res.capVertices[res.capIndices[i]];
                const SbVec3f& b = res.capVertices[res.capIndices[i + 1]];
                const SbVec3f& c = res.capVertices[res.capIndices[i + 2]];
                area += 0.5 * static_cast<double>((b - a).cross(c - a).length());
            }
            return area;
        };

        // 1. Solid 20x20x20 cube sliced at z = 10 -> 400 mm^2 cap, 1 closed loop, hatch segments
        Gui::SectionMeshGroup cube;
        cube.id = "cube";
        appendBox(cube, 0.0f, 20.0f, 0.0f, 20.0f, 0.0f, 20.0f);

        const auto cubeSlice = Gui::SectionMeshSlicer::sliceGroup(
            cube,
            SbVec3f(10.0f, 10.0f, 10.0f),
            SbVec3f(0.0f, 0.0f, 1.0f),
            4.0f,
            0.0f
        );
        QCOMPARE(static_cast<int>(cubeSlice.outlineVertexCounts.size()), 1);
        QVERIFY(cubeSlice.capIndices.size() >= 8);
        QVERIFY(std::abs(calcCapArea(cubeSlice) - 400.0) < 1e-2);
        QVERIFY(!cubeSlice.hatchSegmentPoints.empty());
        QCOMPARE(cubeSlice.hatchSegmentPoints.size() % 2, std::size_t {0});

        // 2. Plane outside mesh returns empty result
        const auto missSlice = Gui::SectionMeshSlicer::sliceGroup(
            cube,
            SbVec3f(0.0f, 0.0f, 50.0f),
            SbVec3f(0.0f, 0.0f, 1.0f),
            4.0f,
            0.0f
        );
        QVERIFY(missSlice.capIndices.empty());
        QVERIFY(missSlice.outlineVertexCounts.empty());

        // 3. Hollow square tube (outer 20x20, inner 10x10) -> 2 outline loops & 300 mm^2 cap area
        Gui::SectionMeshGroup hollow = cube;
        hollow.id = "hollow";
        appendBox(hollow, 5.0f, 15.0f, 5.0f, 15.0f, -1.0f, 21.0f);
        const auto hollowSlice = Gui::SectionMeshSlicer::sliceGroup(
            hollow,
            SbVec3f(10.0f, 10.0f, 10.0f),
            SbVec3f(0.0f, 0.0f, 1.0f),
            3.0f,
            0.0f
        );
        QCOMPARE(static_cast<int>(hollowSlice.outlineVertexCounts.size()), 2);
        QVERIFY(std::abs(calcCapArea(hollowSlice) - 300.0) < 1.0);

        // 4. Tilted plane (45 deg around X) -> 20 * 20*sqrt(2) ~= 565.685 mm^2
        const auto tiltedSlice = Gui::SectionMeshSlicer::sliceGroup(
            cube,
            SbVec3f(10.0f, 10.0f, 10.0f),
            SbVec3f(0.0f, 1.0f, 1.0f),
            4.0f,
            0.0f
        );
        QCOMPARE(static_cast<int>(tiltedSlice.outlineVertexCounts.size()), 1);
        QVERIFY(std::abs(calcCapArea(tiltedSlice) - 400.0 * std::sqrt(2.0)) < 1.0);
    }

    void testSelectionFilterBarModesAndSuspend()
    {
        using Mode = Gui::SelectionFilterBar::FilterMode;
        QVERIFY(Gui::SelectionFilterBar::matchesSubElement(Mode::All, "Part::Box", "Face1"));
        QVERIFY(Gui::SelectionFilterBar::matchesSubElement(Mode::Faces, "Part::Box", "Face3"));
        QVERIFY(Gui::SelectionFilterBar::matchesSubElement(Mode::Faces, "App::Link", "Body.Pad.Face12"));
        QVERIFY(!Gui::SelectionFilterBar::matchesSubElement(Mode::Faces, "Part::Box", "Edge1"));
        QVERIFY(Gui::SelectionFilterBar::matchesSubElement(Mode::Edges, "Part::Box", "Edge7"));
        QVERIFY(!Gui::SelectionFilterBar::matchesSubElement(Mode::Edges, "Part::Box", "Vertex2"));
        QVERIFY(Gui::SelectionFilterBar::matchesSubElement(Mode::Vertices, "Part::Box", "Vertex2"));
        QVERIFY(Gui::SelectionFilterBar::matchesSubElement(Mode::Bodies, "PartDesign::Body", ""));
        QVERIFY(Gui::SelectionFilterBar::matchesSubElement(Mode::Bodies, "Part::Box", "Face1"));

        Gui::SelectionFilterBar bar;
        QCOMPARE(bar.activeFilter(), Mode::All);
        QVERIFY(!bar.hasActiveGate());

        bar.toggleFilterMode(Mode::Edges);
        QCOMPARE(bar.activeFilter(), Mode::Edges);
        QVERIFY(bar.hasActiveGate());

        // Suspending (e.g. Sketcher or TaskDialog opens) removes the gate without losing mode
        bar.setSuspended(true);
        QVERIFY(bar.isSuspended());
        QVERIFY(!bar.hasActiveGate());
        QCOMPARE(bar.activeFilter(), Mode::Edges);

        // Resuming reinstalls the gate
        bar.setSuspended(false);
        QVERIFY(!bar.isSuspended());
        QVERIFY(bar.hasActiveGate());

        // Toggling same mode again returns to All and removes the gate
        bar.toggleFilterMode(Mode::Edges);
        QCOMPARE(bar.activeFilter(), Mode::All);
        QVERIFY(!bar.hasActiveGate());
    }

    void testLiveSectionOverlayControlsAndState()
    {
        Gui::LiveSectionOverlay overlay;
        QVERIFY(!overlay.isActive());
        QCOMPARE(overlay.planePreset(), Gui::LiveSectionOverlay::PlanePreset::XY);
        QVERIFY(overlay.showCap());
        QVERIFY(overlay.showHatch());
        QVERIFY(overlay.showGizmo());

        overlay.setPlanePreset(Gui::LiveSectionOverlay::PlanePreset::XZ);
        QCOMPARE(overlay.planePreset(), Gui::LiveSectionOverlay::PlanePreset::XZ);
        QVERIFY(std::abs(overlay.currentNormal()[1] - (-1.0f)) < 1e-4f);

        overlay.setPlanePreset(Gui::LiveSectionOverlay::PlanePreset::YZ);
        QCOMPARE(overlay.planePreset(), Gui::LiveSectionOverlay::PlanePreset::YZ);
        QVERIFY(std::abs(overlay.currentNormal()[0] - 1.0f) < 1e-4f);

        const SbVec3f beforeFlip = overlay.currentNormal();
        overlay.flipNormal();
        QVERIFY(overlay.isFlipped());
        const SbVec3f afterFlip = overlay.currentNormal();
        QVERIFY((beforeFlip + afterFlip).length() < 1e-4f);

        overlay.setOffset(12.5);
        QVERIFY(std::abs(overlay.offset() - 12.5) < 1e-4);

        overlay.setTiltAngles(15.0, -20.0);
        QVERIFY(std::abs(overlay.tiltU() - 15.0) < 1e-4);
        QVERIFY(std::abs(overlay.tiltV() - (-20.0)) < 1e-4);
        QVERIFY(std::abs(overlay.currentNormal().length() - 1.0f) < 1e-4f);

        overlay.setShowCap(false);
        overlay.setShowHatch(false);
        overlay.setShowGizmo(false);
        QVERIFY(!overlay.showCap());
        QVERIFY(!overlay.showHatch());
        QVERIFY(!overlay.showGizmo());
    }

    void testQuickMeasureHudMassButtonAndEvaluateRibbon()
    {
        Gui::QuickMeasureHud hud;
        hud.setMeasurement(
            QStringLiteral("Volume: 8000 mm³, Mass: 21.6 g"),
            {QStringLiteral("Volume: 8000 mm³"), QStringLiteral("Area: 2400 mm²")}
        );
        QSignalSpy massSpy(&hud, &Gui::QuickMeasureHud::openMassPropertiesRequested);
        auto* massBtn = hud.findChild<QToolButton*>(QStringLiteral("quickMeasureMassBtn"));
        QVERIFY(massBtn != nullptr);
        massBtn->click();
        QCOMPARE(massSpy.count(), 1);

        // Verify Evaluate ribbon contains Phase 6 inspection actions
        auto& ribbonReg = Gui::CommandRibbonRegistry::instance();
        ribbonReg.ensureDefaultsRegistered();
        const auto tabs = ribbonReg.resolveTabsForContext("PartDesignWorkbench", false, false);
        bool foundMassProps = false;
        bool foundSelectionFilter = false;
        bool foundCenterOfMass = false;
        for (const auto& tab : tabs) {
            if (tab.id != "evaluate_tools") {
                continue;
            }
            for (const auto& group : tab.groups) {
                for (const auto& cmd : group.commands) {
                    if (cmd.commandName == "Std_MassProperties") {
                        foundMassProps = true;
                    }
                    else if (cmd.commandName == "Std_ToggleSelectionFilterBar") {
                        foundSelectionFilter = true;
                    }
                    else if (cmd.commandName == "Std_ToggleCenterOfMass") {
                        foundCenterOfMass = true;
                    }
                }
            }
        }
        QVERIFY(foundMassProps);
        QVERIFY(foundSelectionFilter);
        QVERIFY(foundCenterOfMass);
    }

    void testErrorAssistantDiagnosisAndBanner()
    {
        using Banner = Gui::ErrorAssistantBanner;

        const auto openWire = Banner::diagnoseError(
            QStringLiteral("Pad: Failed to validate broken face (Wire is not closed)"),
            QStringLiteral("PartDesign::Pad"),
            QStringLiteral("Pad")
        );
        QVERIFY(openWire.matchedRule);
        QCOMPARE(openWire.actionKind, Banner::ActionKind::OpenSketchHighlightGaps);
        QVERIFY(openWire.summary.contains(QStringLiteral("open gap"), Qt::CaseInsensitive));

        const auto multiSolid = Banner::diagnoseError(
            QStringLiteral("Pad: Result has multiple solids. Only single solid is supported."),
            QStringLiteral("PartDesign::Pad"),
            QStringLiteral("Pad001")
        );
        QVERIFY(multiSolid.matchedRule);
        QCOMPARE(multiSolid.actionKind, Banner::ActionKind::EnableAllowCompound);

        const auto outScope = Banner::diagnoseError(
            QStringLiteral("Links go out of the allowed scope"),
            QStringLiteral("Sketcher::SketchObject"),
            QStringLiteral("Sketch")
        );
        QVERIFY(outScope.matchedRule);
        QCOMPARE(outScope.actionKind, Banner::ActionKind::MoveIntoActiveBody);

        const auto filletFail = Banner::diagnoseError(
            QStringLiteral("BRep_API: command not done"),
            QStringLiteral("PartDesign::Fillet"),
            QStringLiteral("Fillet")
        );
        QVERIFY(filletFail.matchedRule);
        QCOMPARE(filletFail.actionKind, Banner::ActionKind::EditDressUpFeature);

        const auto missingRef = Banner::diagnoseError(
            QStringLiteral("Cannot find ?Face6 reference on BasePad"),
            QStringLiteral("Sketcher::SketchObject"),
            QStringLiteral("Sketch001")
        );
        QVERIFY(missingRef.matchedRule);
        QCOMPARE(missingRef.actionKind, Banner::ActionKind::OpenReferenceRepair);

        const QString treeTip = Banner::formatTreeErrorTooltip(
            QStringLiteral("Failed to validate broken face"),
            QStringLiteral("PartDesign::Pad"),
            QStringLiteral("Pad")
        );
        QVERIFY(treeTip.contains(QStringLiteral("open gap"), Qt::CaseInsensitive));
        QVERIFY(treeTip.contains(QStringLiteral("Failed to validate broken face")));

        QWidget host;
        host.resize(1000, 600);
        Banner banner(&host);
        QVERIFY(!banner.hasActiveError());

        banner.showErrorForObject(
            QStringLiteral("Doc"),
            QStringLiteral("Pad"),
            QStringLiteral("Pad"),
            QStringLiteral("PartDesign::Pad"),
            QStringLiteral("Wire is not closed")
        );
        QVERIFY(banner.hasActiveError());
        QCOMPARE(banner.currentActionKind(), Banner::ActionKind::OpenSketchHighlightGaps);
        QCOMPARE(banner.targetObjectName(), QStringLiteral("Pad"));

        QSignalSpy fixSpy(&banner, &Banner::fixActionRequested);
        auto* fixBtn = banner.findChild<QPushButton*>(QStringLiteral("errorAssistantFixBtn"));
        QVERIFY(fixBtn != nullptr);
        fixBtn->click();
        QCOMPARE(fixSpy.count(), 1);

        banner.clearError();
        QVERIFY(!banner.hasActiveError());
    }

    void testQuickConfigurationPanelRoundTripAndSwitching()
    {
        App::Document* doc = App::GetApplication().newDocument("Phase9ConfigTest");
        QVERIFY(doc != nullptr);

        // Add user variable Length = 60 mm and an object with a Suppressed bool property
        QVERIFY(Gui::QuickVariablePanel::addVariable(
            doc,
            QStringLiteral("Length"),
            QStringLiteral("60 mm"),
            Gui::QuickVariablePanel::VariableKind::Length
        ));
        auto* feat = doc->addObject<App::FeatureTest>("RibFeature");
        auto* suppProp = static_cast<App::PropertyBool*>(feat->addDynamicProperty(
            "App::PropertyBool",
            "Suppressed",
            "Base",
            "Feature suppression flag"
        ));
        suppProp->setValue(false);

        // Capture "Default" configuration (Length=60 mm, RibFeature Suppressed=false)
        QVERIFY(Gui::QuickConfigurationPanel::captureCurrentConfiguration(
            doc,
            QStringLiteral("Default")
        ));

        // Modify design for "Compact" variant (Length=35 mm, RibFeature Suppressed=true)
        App::VarSet* userVs = Gui::QuickVariablePanel::findOrCreateVarSet(doc);
        QVERIFY(userVs != nullptr);
        QVERIFY(!Gui::QuickConfigurationPanel::isConfigStoreObject(userVs));
        QVERIFY(Gui::QuickVariablePanel::updateVariableValue(
            userVs,
            QStringLiteral("Length"),
            QStringLiteral("35 mm")
        ));
        suppProp->setValue(true);
        QVERIFY(Gui::QuickConfigurationPanel::captureCurrentConfiguration(
            doc,
            QStringLiteral("Compact")
        ));

        // Verify QuickVariablePanel excludes the Configurations store VarSet
        const auto vars = Gui::QuickVariablePanel::collectVariables(doc);
        QCOMPARE(static_cast<int>(vars.size()), 1);
        QCOMPARE(vars[0].name, QStringLiteral("Length"));

        // Switch back to Default and verify VarSet + Suppressed restore cleanly
        QVERIFY(Gui::QuickConfigurationPanel::activateConfiguration(doc, QStringLiteral("Default")));
        QCOMPARE(Gui::QuickConfigurationPanel::activeConfigurationName(doc), QStringLiteral("Default"));
        auto* lenProp = dynamic_cast<App::PropertyLength*>(userVs->getPropertyByName("Length"));
        QVERIFY(lenProp != nullptr);
        QVERIFY(std::abs(lenProp->getValue() - 60.0) < 1e-4);
        QCOMPARE(suppProp->getValue(), false);

        // Verify full .FCStd save + reload round-trip preserves all configurations
        QTemporaryDir tmpDir;
        QVERIFY(tmpDir.isValid());
        const QString fcstdPath = tmpDir.filePath(QStringLiteral("config_roundtrip.FCStd"));
        doc->saveAs(fcstdPath.toUtf8().constData());
        const std::string docName = doc->getName();
        App::GetApplication().closeDocument(docName.c_str());

        App::Document* reloaded = App::GetApplication().openDocument(fcstdPath.toUtf8().constData());
        QVERIFY(reloaded != nullptr);
        const QStringList cfgs = Gui::QuickConfigurationPanel::listConfigurations(reloaded);
        QCOMPARE(cfgs.size(), 2);
        QVERIFY(cfgs.contains(QStringLiteral("Default")));
        QVERIFY(cfgs.contains(QStringLiteral("Compact")));

        // Activate Compact on reloaded document and verify values & suppression switch cleanly
        QVERIFY(Gui::QuickConfigurationPanel::activateConfiguration(
            reloaded,
            QStringLiteral("Compact")
        ));
        App::VarSet* reloadedVs = Gui::QuickVariablePanel::findOrCreateVarSet(reloaded);
        auto* reloadedLen = dynamic_cast<App::PropertyLength*>(
            reloadedVs ? reloadedVs->getPropertyByName("Length") : nullptr
        );
        QVERIFY(reloadedLen != nullptr);
        QVERIFY(std::abs(reloadedLen->getValue() - 35.0) < 1e-4);
        auto* reloadedFeat = reloaded->getObject("RibFeature");
        auto* reloadedSupp = dynamic_cast<App::PropertyBool*>(
            reloadedFeat ? reloadedFeat->getPropertyByName("Suppressed") : nullptr
        );
        QVERIFY(reloadedSupp != nullptr);
        QCOMPARE(reloadedSupp->getValue(), true);

        App::GetApplication().closeDocument(reloaded->getName());
    }

    void testAppearanceSwatchPanelAndStudioPresets()
    {
        using Panel = Gui::AppearanceSwatchPanel;
        const auto& swatches = Panel::presets();
        QVERIFY(swatches.size() >= 12U);

        const auto* brass = Panel::findPresetById(QStringLiteral("brass_machined"));
        QVERIFY(brass != nullptr);
        QVERIFY(std::abs(brass->densityKgM3 - 8500.0) < 1e-3);

        const auto* acrylic = Panel::findPresetById(QStringLiteral("acrylic_clear"));
        QVERIFY(acrylic != nullptr);
        QVERIFY(acrylic->transparency > 0.5f);

        App::Document* doc = App::GetApplication().newDocument("Phase10AppearanceTest");
        QVERIFY(doc != nullptr);
        auto* feat = doc->addObject<App::FeatureTest>("Bracket");
        QVERIFY(Panel::applySwatchToObject(feat, *brass));

        auto* densProp = dynamic_cast<App::PropertyFloat*>(feat->getPropertyByName("ModernDensityKgM3"));
        auto* matProp = dynamic_cast<App::PropertyString*>(feat->getPropertyByName("ModernMaterialName"));
        QVERIFY(densProp != nullptr);
        QVERIFY(matProp != nullptr);
        QVERIFY(std::abs(densProp->getValue() - 8500.0) < 1e-3);
        QCOMPARE(QString::fromUtf8(matProp->getValue()), QStringLiteral("Brass"));

        Panel panel;
        QVERIFY(!panel.isOpen());
        panel.setOpen(true);
        QVERIFY(panel.isOpen());
        QVERIFY(!panel.isFaceBrushActive());
        panel.setFaceBrushActive(true);
        QVERIFY(panel.isFaceBrushActive());

        Panel::applyStudioLightingPreset(Panel::StudioPreset::CleanStudio, nullptr);
        auto hView = App::GetApplication().GetParameterGroupByPath(
            "User parameter:BaseApp/Preferences/View"
        );
        QVERIFY(hView->GetBool("Gradient", false));

        App::GetApplication().closeDocument(doc->getName());
    }
};

// NOLINTEND(readability-magic-numbers)

QTEST_MAIN(testModernUiShell)

#include "ModernUiShellTest.moc"
