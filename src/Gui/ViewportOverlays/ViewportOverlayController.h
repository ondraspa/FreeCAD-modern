// SPDX-License-Identifier: LGPL-2.1-or-later

/***************************************************************************
 *   Copyright (c) 2026 FreeCAD Contributors                               *
 *                                                                         *
 *   This file is part of FreeCAD.                                         *
 *                                                                         *
 *   FreeCAD is free software: you can redistribute it and/or modify it    *
 *   under the terms of the GNU Lesser General Public License as           *
 *   published by the Free Software Foundation; either version 2.1 of the  *
 *   License, or (at your option) any later version.                       *
 *                                                                         *
 *   FreeCAD is distributed in the hope that it will be useful, but        *
 *   WITHOUT ANY WARRANTY; without even the implied warranty of            *
 *   MERCHANTABILITY or FITNESS FOR A PARTICULAR PURPOSE. See the GNU      *
 *   Lesser General Public License for more details.                       *
 *                                                                         *
 *   You should have received a copy of the GNU Library General Public     *
 *   License along with FreeCAD. If not, see                               *
 *   <https://www.gnu.org/licenses/>.                                      *
 *                                                                         *
 ***************************************************************************/

#pragma once

#include <string>
#include <utility>
#include <vector>

#include <QObject>
#include <QPoint>
#include <QPointer>
#include <QStringList>
#include <fastsignals/signal.h>

#include <Base/Parameter.h>
#include <FCGlobal.h>
#include <Gui/Selection/Selection.h>

#include "IsolateOverlayBar.h"

class QMdiArea;
class QWidget;

namespace Gui
{

class AppearanceSwatchPanel;
class CommandSearchPopup;
class ConfirmationCorner;
class ContextMiniToolbar;
class ErrorAssistantBanner;
class HeadsUpViewBar;
class LiveSectionOverlay;
class MDIView;
class MainWindow;
class MouseGestureWheel;
class QuickMeasureHud;
class SelectionBreadcrumbs;
class SelectionFilterBar;
class ShortcutBarPopup;
class ViewOrientationPopover;

namespace TaskView
{
class TaskDialog;
}

/**
 * Coordinates modern viewport overlays across active 3D and 2D MDIViews:
 * - HeadsUpViewBar (top-center viewport overlay)
 * - IsolateOverlayBar (top-center banner during Isolate mode)
 * - ErrorAssistantBanner (plain-language recompute error banner with 1-click guided fixes)
 * - LiveSectionOverlay (real-time capped 3D section view with 3D drag gizmo)
 * - SelectionFilterBar (bottom-center Alt+F / E / X / V / B 3D selection filter bar)
 * - AppearanceSwatchPanel (collapsible material swatches, face brush & studio lighting drawer)
 * - SelectionBreadcrumbs (top-left hierarchy breadcrumbs shown only on active selection)
 * - ConfirmationCorner (top-right OK / Cancel overlay during active TaskDialogs)
 * - QuickMeasureHud (bottom-right floating Live Measure Pill)
 * - ContextMiniToolbar (near-cursor selection quick-action bar)
 * - ShortcutBarPopup (S-Key context palette)
 * - ViewOrientationPopover (Shift+Space floating orientation popover)
 * - CommandSearchPopup (Alt+C / Cmd+K / Ribbon Search fuzzy command launcher)
 * - MouseGestureWheel (Right-drag radial gesture wheel)
 */
class GuiExport ViewportOverlayController: public QObject, public SelectionObserver
{
    Q_OBJECT

public:
    explicit ViewportOverlayController(MainWindow* mainWindow);
    ~ViewportOverlayController() override;

    HeadsUpViewBar* headsUpViewBar() const;
    ConfirmationCorner* confirmationCorner() const;
    ContextMiniToolbar* contextMiniToolbar() const;
    ErrorAssistantBanner* errorAssistantBanner() const;
    AppearanceSwatchPanel* appearanceSwatchPanel() const;
    SelectionBreadcrumbs* selectionBreadcrumbs() const;
    ShortcutBarPopup* shortcutBarPopup() const;
    MouseGestureWheel* mouseGestureWheel() const;
    CommandSearchPopup* commandSearchPopup() const;
    QuickMeasureHud* quickMeasureHud() const;
    IsolateOverlayBar* isolateOverlayBar() const;
    ViewOrientationPopover* viewOrientationPopover() const;
    LiveSectionOverlay* liveSectionOverlay() const;
    SelectionFilterBar* selectionFilterBar() const;

    void triggerShortcutBarAtCursor();
    void triggerCommandSearch(const QPoint& anchorGlobalPos = QPoint());
    void triggerViewOrientationPopover(const QPoint& anchorGlobalPos = QPoint());

    /// Real-time capped 3D Section View (returns false if modern overlays disabled).
    bool isModernOverlaysEnabled() const;
    bool toggleLiveSectionView();

    /// Floating 3D Selection Filter Bar (`Alt+F`).
    void toggleSelectionFilterBar();

    /// Quick Appearance & Material Swatch + Studio Lighting Drawer.
    void toggleAppearancesPanel();

    /// Isolate mode: isolates currently selected objects and shows IsolateOverlayBar.
    bool isolateSelection();
    void setIsolateContextMode(IsolateOverlayBar::ContextMode mode);
    void exitIsolate();
    bool isIsolating() const;

    /// Hover-hide (`Y`) and restore (`Shift+Y`).
    bool hoverHideUnderCursor();
    bool restoreLastHoverHidden();

public Q_SLOTS:
    void onWindowActivated(Gui::MDIView* view);
    void onWorkbenchActivated(const QString& workbenchName);
    void onTaskDialogShown(Gui::TaskView::TaskDialog* dialog);
    void onTaskDialogClosed();
    void onQuickMeasureChanged(const QString& summary, const QStringList& details);
    void repositionOverlays();

protected:
    bool eventFilter(QObject* watched, QEvent* event) override;
    void onSelectionChanged(const SelectionChanges& msg) override;

private:
    struct IsolateSnapshot
    {
        std::string docName;
        std::string objName;
        bool wasVisible {true};
        int origTransparency {0};
        bool hasTransparency {false};
        bool isIsolated {false};
        bool isAncestor {false};
    };

    void loadPreferences();
    MDIView* resolveCurrentView() const;
    void attachToView(MDIView* view);
    void detachFromView();
    void refreshHeadsUpBar();
    void refreshConfirmationCorner();
    void refreshSelectionBreadcrumbs();
    void refreshErrorAssistant(const App::Document* doc = nullptr);
    void handleErrorAssistantFix(
        const QString& docName,
        const QString& objName,
        int actionKind
    );
    void maybeShowMiniToolbar(const QPoint& globalPos);
    void applyIsolateMode(IsolateOverlayBar::ContextMode mode);

    static bool isView3D(const MDIView* view);
    static bool isDrawingView(const MDIView* view);
    static bool isTextInputFocused();
    static bool isTopRightNaviCubeVisible();

    QPointer<MainWindow> m_mainWindow;
    QPointer<QMdiArea> m_mdiArea;
    QPointer<MDIView> m_activeView;
    QPointer<QWidget> m_watchedViewport;

    QPointer<HeadsUpViewBar> m_headsUpBar;
    QPointer<ConfirmationCorner> m_confirmationCorner;
    QPointer<ContextMiniToolbar> m_miniToolbar;
    QPointer<ErrorAssistantBanner> m_errorAssistantBanner;
    QPointer<AppearanceSwatchPanel> m_appearanceSwatchPanel;
    QPointer<SelectionBreadcrumbs> m_selectionBreadcrumbs;
    QPointer<ShortcutBarPopup> m_shortcutPopup;
    QPointer<MouseGestureWheel> m_mouseGestureWheel;
    QPointer<CommandSearchPopup> m_commandSearchPopup;
    QPointer<QuickMeasureHud> m_quickMeasureHud;
    QPointer<IsolateOverlayBar> m_isolateOverlayBar;
    QPointer<ViewOrientationPopover> m_viewOrientationPopover;
    QPointer<LiveSectionOverlay> m_liveSectionOverlay;
    QPointer<SelectionFilterBar> m_selectionFilterBar;

    std::string m_activeWorkbench;
    bool m_inSketchEdit {false};
    bool m_selectionPendingMiniBar {false};
    QPoint m_mousePressGlobalPos;
    bool m_rightDragPending {false};
    bool m_suppressNextContextMenu {false};
    QPoint m_rightPressGlobalPos;

    bool m_isolating {false};
    IsolateOverlayBar::ContextMode m_isolateMode {IsolateOverlayBar::ContextMode::Hidden};
    std::vector<IsolateSnapshot> m_isolateSnapshots;
    std::vector<std::pair<std::string, std::string>> m_hoverHiddenStack;

    bool m_showHeadsUpBar {true};
    bool m_showConfirmationCorner {true};
    bool m_showContextMiniToolbar {true};
    bool m_showSelectionBreadcrumbs {true};
    bool m_showQuickMeasureHud {true};
    bool m_enableShortcutBar {true};
    bool m_enableMouseGestures {true};
    int m_mouseGestureCount {4};

    ParameterGrp::handle m_hMainWin;
    ParameterGrp::handle m_hNaviCube;
    fastsignals::scoped_connection m_connParam;
    fastsignals::scoped_connection m_connInEdit;
    fastsignals::scoped_connection m_connResetEdit;
    fastsignals::scoped_connection m_connDeleteDoc;
    fastsignals::scoped_connection m_connRecomputed;
};

}  // namespace Gui
