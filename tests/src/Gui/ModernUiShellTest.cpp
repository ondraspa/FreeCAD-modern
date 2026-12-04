// SPDX-License-Identifier: LGPL-2.1-or-later

#include <QAction>
#include <QDialogButtonBox>
#include <QLabel>
#include <QSignalSpy>
#include <QTest>
#include <QToolButton>
#include <QWidget>

#include <Gui/CommandRibbon/CommandRibbonBar.h>
#include <Gui/CommandRibbon/CommandRibbonRegistry.h>
#include <Gui/CommandRibbon/CommandSearchPopup.h>
#include <Gui/ViewportOverlays/ConfirmationCorner.h>
#include <Gui/ViewportOverlays/ContextMiniToolbar.h>
#include <Gui/ViewportOverlays/HeadsUpViewBar.h>
#include <Gui/ViewportOverlays/IsolateOverlayBar.h>
#include <Gui/ViewportOverlays/MouseGestureWheel.h>
#include <Gui/ViewportOverlays/QuickMeasureHud.h>
#include <Gui/ViewportOverlays/SelectionBreadcrumbs.h>
#include <Gui/ViewportOverlays/ShortcutBarPopup.h>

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
        QCOMPARE(static_cast<int>(tabs.size()), 4);
        QCOMPARE(ribbon.activeTabId(), std::string("part_features"));

        QVERIFY(ribbon.selectTabById("evaluate_tools"));
        QCOMPARE(ribbon.activeTabId(), std::string("evaluate_tools"));

        // Auto-switch to sketch tab during sketch edit
        ribbon.refreshContext("PartDesignWorkbench", true, false);
        QCOMPARE(ribbon.activeTabId(), std::string("sketch_tools"));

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
                .documentName = "PartDoc",
                .objectName = "Body",
                .isSelected = false,
            },
            Gui::BreadcrumbNode {
                .label = QStringLiteral("Pad"),
                .documentName = "PartDoc",
                .objectName = "Pad",
                .isSelected = false,
            },
            Gui::BreadcrumbNode {
                .label = QStringLiteral("Face6"),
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
        QCOMPARE(static_cast<int>(ribbon.visibleTabIds().size()), 4);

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
};

// NOLINTEND(readability-magic-numbers)

QTEST_MAIN(testModernUiShell)

#include "ModernUiShellTest.moc"
