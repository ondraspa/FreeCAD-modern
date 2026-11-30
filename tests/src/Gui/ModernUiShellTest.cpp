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
#include <Gui/ViewportOverlays/ConfirmationCorner.h>
#include <Gui/ViewportOverlays/ContextMiniToolbar.h>
#include <Gui/ViewportOverlays/HeadsUpViewBar.h>
#include <Gui/ViewportOverlays/MouseGestureWheel.h>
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
    }
};

// NOLINTEND(readability-magic-numbers)

QTEST_MAIN(testModernUiShell)

#include "ModernUiShellTest.moc"
