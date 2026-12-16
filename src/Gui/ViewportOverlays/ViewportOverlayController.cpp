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

#include <algorithm>
#include <set>
#include <vector>

#include <QAbstractScrollArea>
#include <QAbstractSpinBox>
#include <QApplication>
#include <QComboBox>
#include <QCursor>
#include <QDockWidget>
#include <QEvent>
#include <QKeyEvent>
#include <QLineEdit>
#include <QMdiArea>
#include <QMdiSubWindow>
#include <QMouseEvent>
#include <QPlainTextEdit>
#include <QTextEdit>
#include <QTimer>

#include <App/Application.h>
#include <App/Document.h>
#include <App/DocumentObject.h>
#include <App/GeoFeatureGroupExtension.h>
#include <App/GroupExtension.h>
#include <App/PropertyLinks.h>
#include <App/PropertyStandard.h>
#include <Base/Type.h>
#include <Gui/Application.h>
#include <Gui/Command.h>
#include <Gui/CommandRibbon/CommandSearchPopup.h>
#include <Gui/Control.h>
#include <Gui/Document.h>
#include <Gui/MDIView.h>
#include <Gui/MainWindow.h>
#include <Gui/Selection/SelectionObject.h>
#include <Gui/TaskView/TaskDialog.h>
#include <Gui/View3DInventor.h>
#include <Gui/View3DInventorViewer.h>
#include <Gui/ViewProviderDocumentObject.h>

#include "AppearanceSwatchPanel.h"
#include "ConfirmationCorner.h"
#include "ContextActionRegistry.h"
#include "ContextMiniToolbar.h"
#include "ErrorAssistantBanner.h"
#include "HeadsUpViewBar.h"
#include "IsolateOverlayBar.h"
#include "LiveSectionOverlay.h"
#include "MouseGestureWheel.h"
#include "QuickMeasureHud.h"
#include "SelectionBreadcrumbs.h"
#include "SelectionFilterBar.h"
#include "ShortcutBarPopup.h"
#include "ViewOrientationPopover.h"
#include "ViewportOverlayController.h"

namespace Gui
{

namespace
{

constexpr int kClickDragThresholdPx = 6;
constexpr int kMouseGestureDragThresholdPx = 18;
constexpr int kIsolateContextTransparency = 85;

QString displayNameForShortcutContext(const std::string& contextId)
{
    if (contextId == "Part") {
        return QCoreApplication::translate("ShortcutBar", "Part Shortcuts");
    }
    if (contextId == "Sketch") {
        return QCoreApplication::translate("ShortcutBar", "Sketch Shortcuts");
    }
    if (contextId == "Assembly") {
        return QCoreApplication::translate("ShortcutBar", "Assembly Shortcuts");
    }
    if (contextId == "Drawing") {
        return QCoreApplication::translate("ShortcutBar", "Drawing Shortcuts");
    }
    if (contextId == "FEM") {
        return QCoreApplication::translate("ShortcutBar", "FEM · CFD · Topology");
    }
    if (contextId == "StretchTent") {
        return QCoreApplication::translate("ShortcutBar", "Stretch Tent (Freeform & RHI)");
    }
    if (contextId == "GeodesicDome") {
        return QCoreApplication::translate("ShortcutBar", "Geodesic Dome (Event & House)");
    }
    if (contextId == "Tensile") {
        return QCoreApplication::translate("ShortcutBar", "Membrane (Formfinder & K3-Tent)");
    }
    return QCoreApplication::translate("ShortcutBar", "Quick Shortcuts");
}

bool isOriginOrHelperObject(const App::DocumentObject* obj)
{
    if (!obj) {
        return true;
    }
    static const Base::Type originType = Base::Type::fromName("App::Origin");
    static const Base::Type originFeatType = Base::Type::fromName("App::OriginFeature");
    static const Base::Type planeType = Base::Type::fromName("App::Plane");
    static const Base::Type lineType = Base::Type::fromName("App::Line");
    if ((!originType.isBad() && obj->isDerivedFrom(originType))
        || (!originFeatType.isBad() && obj->isDerivedFrom(originFeatType))
        || (!planeType.isBad() && obj->isDerivedFrom(planeType))
        || (!lineType.isBad() && obj->isDerivedFrom(lineType))) {
        return true;
    }
    return false;
}

App::DocumentObject* resolveHideableOwner(App::DocumentObject* obj)
{
    if (!obj) {
        return nullptr;
    }
    static const Base::Type bodyType = Base::Type::fromName("PartDesign::Body");
    static const Base::Type linkType = Base::Type::fromName("App::Link");
    if (!linkType.isBad() && obj->isDerivedFrom(linkType)) {
        return obj;
    }
    if (!bodyType.isBad() && obj->isDerivedFrom(bodyType)) {
        return obj;
    }
    // If a PartDesign feature inside a Body is hovered/selected, isolate/hide its owning Body
    for (App::DocumentObject* parent : obj->getInList()) {
        if (parent && !bodyType.isBad() && parent->isDerivedFrom(bodyType)) {
            return parent;
        }
    }
    return obj;
}

}  // namespace

ViewportOverlayController::ViewportOverlayController(MainWindow* mainWindow)
    : QObject(mainWindow)
    , SelectionObserver(true)
    , m_mainWindow(mainWindow)
{
    ContextActionRegistry::instance().ensureDefaultsRegistered();

    m_mdiArea = m_mainWindow ? m_mainWindow->getMdiArea() : nullptr;
    QWidget* overlayHost
        = m_mdiArea ? static_cast<QWidget*>(m_mdiArea.data()) : static_cast<QWidget*>(m_mainWindow.data());

    m_headsUpBar = new HeadsUpViewBar(overlayHost);
    m_isolateOverlayBar = new IsolateOverlayBar(overlayHost);
    m_errorAssistantBanner = new ErrorAssistantBanner(overlayHost);
    m_appearanceSwatchPanel = new AppearanceSwatchPanel(overlayHost);
    m_liveSectionOverlay = new LiveSectionOverlay(overlayHost);
    m_selectionFilterBar = new SelectionFilterBar(overlayHost);
    m_confirmationCorner = new ConfirmationCorner(overlayHost);
    m_selectionBreadcrumbs = new SelectionBreadcrumbs(overlayHost);
    m_quickMeasureHud = new QuickMeasureHud(overlayHost);
    m_miniToolbar = new ContextMiniToolbar(m_mainWindow);
    m_shortcutPopup = new ShortcutBarPopup(m_mainWindow);
    m_viewOrientationPopover = new ViewOrientationPopover(m_mainWindow);
    m_commandSearchPopup = new CommandSearchPopup(m_mainWindow);
    m_mouseGestureWheel = new MouseGestureWheel(m_mainWindow);

    if (m_mdiArea) {
        m_mdiArea->installEventFilter(this);
    }
    if (m_mainWindow) {
        m_mainWindow->installEventFilter(this);
    }

    connect(m_confirmationCorner, &ConfirmationCorner::accepted, this, []() {
        Control().accept();
    });
    connect(m_confirmationCorner, &ConfirmationCorner::rejected, this, []() {
        Control().reject();
    });
    connect(
        m_isolateOverlayBar,
        &IsolateOverlayBar::contextModeChanged,
        this,
        &ViewportOverlayController::setIsolateContextMode
    );
    connect(
        m_isolateOverlayBar,
        &IsolateOverlayBar::exitRequested,
        this,
        &ViewportOverlayController::exitIsolate
    );
    connect(
        m_errorAssistantBanner,
        &ErrorAssistantBanner::fixActionRequested,
        this,
        [this](
            const QString& docName,
            const QString& objName,
            ErrorAssistantBanner::ActionKind actionKind
        ) { handleErrorAssistantFix(docName, objName, static_cast<int>(actionKind)); }
    );
    connect(m_errorAssistantBanner, &ErrorAssistantBanner::dismissed, this, [this]() {
        repositionOverlays();
    });
    connect(m_quickMeasureHud, &QuickMeasureHud::openMeasureRequested, this, []() {
        if (Application::Instance) {
            Application::Instance->commandManager().runCommandByName("Std_Measure");
        }
    });
    connect(m_quickMeasureHud, &QuickMeasureHud::openMassPropertiesRequested, this, []() {
        if (Application::Instance) {
            Application::Instance->commandManager().runCommandByName("Std_MassProperties");
        }
    });
    connect(
        m_liveSectionOverlay,
        &LiveSectionOverlay::activeStateChanged,
        this,
        [this](bool) { repositionOverlays(); }
    );
    connect(
        m_selectionFilterBar,
        &SelectionFilterBar::filterModeChanged,
        this,
        [this](SelectionFilterBar::FilterMode) { repositionOverlays(); }
    );
    connect(
        m_selectionBreadcrumbs,
        &SelectionBreadcrumbs::nodeClicked,
        this,
        [](const std::string& docName, const std::string& objName, const std::string& subElement) {
            if (docName.empty() || objName.empty()) {
                return;
            }
            Selection().clearSelection();
            Selection().addSelection(
                docName.c_str(),
                objName.c_str(),
                subElement.empty() ? nullptr : subElement.c_str()
            );
        }
    );

    connect(&Control(), &ControlSingleton::dialogShown, this, &ViewportOverlayController::onTaskDialogShown);
    connect(&Control(), &ControlSingleton::dialogClosed, this, &ViewportOverlayController::onTaskDialogClosed);

    if (m_mainWindow) {
        connect(m_mainWindow, &MainWindow::windowActivated, this, &ViewportOverlayController::onWindowActivated);
        connect(
            m_mainWindow,
            &MainWindow::workbenchActivated,
            this,
            &ViewportOverlayController::onWorkbenchActivated
        );
        connect(
            m_mainWindow,
            &MainWindow::quickMeasureChanged,
            this,
            &ViewportOverlayController::onQuickMeasureChanged
        );
    }

    m_hMainWin = App::GetApplication().GetParameterGroupByPath(
        "User parameter:BaseApp/Preferences/MainWindow"
    );
    m_hNaviCube = App::GetApplication().GetParameterGroupByPath(
        "User parameter:BaseApp/Preferences/NaviCube"
    );
    loadPreferences();

    m_connParam = App::GetApplication().GetUserParameter().signalParamChanged.connect(
        [this](ParameterGrp* param, ParameterGrp::ParamType, const char* name, const char*) {
            if (!name) {
                return;
            }
            if (param == m_hMainWin || param == m_hNaviCube) {
                loadPreferences();
                refreshHeadsUpBar();
                refreshConfirmationCorner();
                refreshSelectionBreadcrumbs();
                if (!m_showQuickMeasureHud && m_quickMeasureHud) {
                    m_quickMeasureHud->clearMeasurement();
                }
                repositionOverlays();
                if (!m_showContextMiniToolbar && m_miniToolbar) {
                    m_miniToolbar->dismiss();
                }
            }
        }
    );

    m_connDeleteDoc = App::GetApplication().signalDeleteDocument.connect(
        [this](const App::Document& doc) {
            const std::string docName = doc.getName();
            if (m_liveSectionOverlay && m_liveSectionOverlay->isActive()) {
                m_liveSectionOverlay->deactivate();
            }
            if (m_errorAssistantBanner
                && m_errorAssistantBanner->targetDocumentName().toStdString() == docName) {
                m_errorAssistantBanner->clearError();
            }
            if (m_isolating) {
                bool matched = false;
                for (const auto& snap : m_isolateSnapshots) {
                    if (snap.docName == docName) {
                        matched = true;
                        break;
                    }
                }
                if (matched) {
                    m_isolateSnapshots.clear();
                    m_isolating = false;
                    if (m_isolateOverlayBar) {
                        m_isolateOverlayBar->dismiss();
                    }
                }
            }
            std::erase_if(m_hoverHiddenStack, [&docName](const auto& item) {
                return item.first == docName;
            });
        }
    );

    m_connRecomputed = App::GetApplication().signalRecomputed.connect(
        [this](const App::Document& doc) {
            const std::string docName = doc.getName();
            QTimer::singleShot(0, this, [this, docName]() {
                refreshErrorAssistant(App::GetApplication().getDocument(docName.c_str()));
            });
        }
    );

    if (Application::Instance) {
        m_connInEdit = Application::Instance->signalInEdit.connect(
            [this](const ViewProviderDocumentObject& vp) {
                const App::DocumentObject* obj = vp.getObject();
                const Base::Type sketchType = Base::Type::fromName("Sketcher::SketchObject");
                if (obj && !sketchType.isBad() && obj->isDerivedFrom(sketchType)) {
                    m_inSketchEdit = true;
                    if (m_selectionFilterBar) {
                        m_selectionFilterBar->setSuspended(true);
                    }
                    if (m_errorAssistantBanner) {
                        m_errorAssistantBanner->hide();
                    }
                }
            }
        );
        m_connResetEdit = Application::Instance->signalResetEdit.connect(
            [this](const ViewProviderDocumentObject& vp) {
                const App::DocumentObject* obj = vp.getObject();
                const Base::Type sketchType = Base::Type::fromName("Sketcher::SketchObject");
                if (obj && !sketchType.isBad() && obj->isDerivedFrom(sketchType)) {
                    m_inSketchEdit = false;
                    if (m_selectionFilterBar) {
                        m_selectionFilterBar->setSuspended(Control().activeDialog() != nullptr);
                    }
                    refreshErrorAssistant(obj ? obj->getDocument() : nullptr);
                }
            }
        );
    }
}

ViewportOverlayController::~ViewportOverlayController()
{
    if (m_liveSectionOverlay) {
        m_liveSectionOverlay->deactivate();
    }
    if (m_selectionFilterBar) {
        m_selectionFilterBar->clearFilter();
    }
    detachFromView();
    if (m_mdiArea) {
        m_mdiArea->removeEventFilter(this);
    }
    if (m_mainWindow) {
        m_mainWindow->removeEventFilter(this);
    }
}

HeadsUpViewBar* ViewportOverlayController::headsUpViewBar() const
{
    return m_headsUpBar;
}

ConfirmationCorner* ViewportOverlayController::confirmationCorner() const
{
    return m_confirmationCorner;
}

ContextMiniToolbar* ViewportOverlayController::contextMiniToolbar() const
{
    return m_miniToolbar;
}

ErrorAssistantBanner* ViewportOverlayController::errorAssistantBanner() const
{
    return m_errorAssistantBanner;
}

AppearanceSwatchPanel* ViewportOverlayController::appearanceSwatchPanel() const
{
    return m_appearanceSwatchPanel;
}

SelectionBreadcrumbs* ViewportOverlayController::selectionBreadcrumbs() const
{
    return m_selectionBreadcrumbs;
}

ShortcutBarPopup* ViewportOverlayController::shortcutBarPopup() const
{
    return m_shortcutPopup;
}

MouseGestureWheel* ViewportOverlayController::mouseGestureWheel() const
{
    return m_mouseGestureWheel;
}

CommandSearchPopup* ViewportOverlayController::commandSearchPopup() const
{
    return m_commandSearchPopup;
}

QuickMeasureHud* ViewportOverlayController::quickMeasureHud() const
{
    return m_quickMeasureHud;
}

IsolateOverlayBar* ViewportOverlayController::isolateOverlayBar() const
{
    return m_isolateOverlayBar;
}

ViewOrientationPopover* ViewportOverlayController::viewOrientationPopover() const
{
    return m_viewOrientationPopover;
}

LiveSectionOverlay* ViewportOverlayController::liveSectionOverlay() const
{
    return m_liveSectionOverlay;
}

SelectionFilterBar* ViewportOverlayController::selectionFilterBar() const
{
    return m_selectionFilterBar;
}

bool ViewportOverlayController::isModernOverlaysEnabled() const
{
    return m_showHeadsUpBar;
}

void ViewportOverlayController::loadPreferences()
{
    m_showHeadsUpBar = m_hMainWin->GetBool("ShowHeadsUpViewBar", true);
    m_showConfirmationCorner = m_hMainWin->GetBool("ShowConfirmationCorner", true);
    m_showContextMiniToolbar = m_hMainWin->GetBool("ShowContextMiniToolbar", true);
    m_showSelectionBreadcrumbs = m_hMainWin->GetBool("ShowSelectionBreadcrumbs", true);
    m_showQuickMeasureHud = m_hMainWin->GetBool("ShowQuickMeasureHud", true);
    m_enableShortcutBar = m_hMainWin->GetBool("EnableShortcutBar", true);
    m_enableMouseGestures = m_hMainWin->GetBool("EnableMouseGestures", true);
    const long count = m_hMainWin->GetInt("MouseGestureCount", 4);
    m_mouseGestureCount = (count >= 8) ? 8 : 4;
}

bool ViewportOverlayController::isView3D(const MDIView* view)
{
    return view && view->isDerivedFrom<View3DInventor>();
}

bool ViewportOverlayController::isDrawingView(const MDIView* view)
{
    if (!view) {
        return false;
    }
    const Base::Type tdPageType = Base::Type::fromName("TechDrawGui::MDIViewPage");
    return !tdPageType.isBad() && view->isDerivedFrom(tdPageType);
}

bool ViewportOverlayController::isTextInputFocused()
{
    QWidget* focused = QApplication::focusWidget();
    if (!focused) {
        return false;
    }
    if (qobject_cast<QLineEdit*>(focused) || qobject_cast<QTextEdit*>(focused)
        || qobject_cast<QPlainTextEdit*>(focused) || qobject_cast<QAbstractSpinBox*>(focused)) {
        return true;
    }
    if (auto* combo = qobject_cast<QComboBox*>(focused)) {
        return combo->isEditable();
    }
    return false;
}

bool ViewportOverlayController::isTopRightNaviCubeVisible()
{
    auto hNavi = App::GetApplication().GetParameterGroupByPath(
        "User parameter:BaseApp/Preferences/NaviCube"
    );
    const bool showCube = hNavi->GetBool("ShowNaviCube", true);
    const int corner = static_cast<int>(hNavi->GetInt("CornerNaviCube", 1));
    // Corner 1 is NaviCube::TopRight
    return showCube && corner == 1;
}

void ViewportOverlayController::detachFromView()
{
    m_rightDragPending = false;
    m_suppressNextContextMenu = false;
    if (m_mouseGestureWheel) {
        m_mouseGestureWheel->cancelGesture();
    }
    if (m_watchedViewport) {
        m_watchedViewport->removeEventFilter(this);
        m_watchedViewport = nullptr;
    }
    if (m_quickMeasureHud) {
        m_quickMeasureHud->clearMeasurement();
    }
    if (m_activeView) {
        m_activeView->removeEventFilter(this);
        m_activeView = nullptr;
    }
}

void ViewportOverlayController::attachToView(MDIView* view)
{
    detachFromView();
    m_activeView = view;
    if (!m_activeView) {
        return;
    }

    m_activeView->installEventFilter(this);

    // Install on the inner graphics viewport so mouse releases and S-key presses inside
    // Coin3D (View3DInventorViewer) or TechDraw (QGraphicsView) are observed cleanly.
    if (auto* view3d = freecad_cast<View3DInventor*>(m_activeView.data())) {
        if (auto* viewer = view3d->getViewer()) {
            m_watchedViewport = viewer->viewport() ? viewer->viewport() : static_cast<QWidget*>(viewer);
        }
    }
    else if (QWidget* central = m_activeView->centralWidget()) {
        if (auto* scrollArea = qobject_cast<QAbstractScrollArea*>(central)) {
            m_watchedViewport = scrollArea->viewport() ? scrollArea->viewport() : central;
        }
        else {
            m_watchedViewport = central;
        }
    }

    if (m_watchedViewport && m_watchedViewport != m_activeView) {
        m_watchedViewport->installEventFilter(this);
    }
}

MDIView* ViewportOverlayController::resolveCurrentView() const
{
    if (m_activeView) {
        return m_activeView.data();
    }
    if (m_mainWindow) {
        if (MDIView* win = m_mainWindow->activeWindow()) {
            return win;
        }
    }
    if (m_mdiArea) {
        if (QMdiSubWindow* sub = m_mdiArea->currentSubWindow()) {
            if (auto* view = qobject_cast<MDIView*>(sub->widget())) {
                return view;
            }
        }
    }
    if (Application::Instance) {
        if (Gui::Document* doc = Application::Instance->activeDocument()) {
            return doc->getActiveView();
        }
    }
    return nullptr;
}

void ViewportOverlayController::onWindowActivated(MDIView* view)
{
    if (m_miniToolbar) {
        m_miniToolbar->dismiss();
    }
    // Transient focus changes (e.g. closing Formula Editor or focusing Model tree) can emit
    // windowActivated(nullptr) while a 3D/Drawing MDI tab is still open and visible.
    if (!view && m_mdiArea) {
        if (QMdiSubWindow* sub = m_mdiArea->currentSubWindow()) {
            if (auto* subView = qobject_cast<MDIView*>(sub->widget());
                subView && sub->isVisible()) {
                view = subView;
            }
        }
    }
    attachToView(view);
    refreshHeadsUpBar();
    refreshConfirmationCorner();
    refreshSelectionBreadcrumbs();
    refreshErrorAssistant(view ? view->getAppDocument() : nullptr);
    repositionOverlays();
}

void ViewportOverlayController::onWorkbenchActivated(const QString& workbenchName)
{
    m_activeWorkbench = workbenchName.toStdString();
    if (m_miniToolbar) {
        m_miniToolbar->dismiss();
    }
    refreshHeadsUpBar();
    refreshSelectionBreadcrumbs();
    repositionOverlays();
}

void ViewportOverlayController::onTaskDialogShown(TaskView::TaskDialog* dialog)
{
    if (m_selectionFilterBar) {
        m_selectionFilterBar->setSuspended(true);
    }
    if (m_errorAssistantBanner) {
        m_errorAssistantBanner->hide();
    }
    if (!m_confirmationCorner) {
        return;
    }
    if (!m_showConfirmationCorner || !m_activeView
        || (!isView3D(m_activeView) && !isDrawingView(m_activeView))) {
        m_confirmationCorner->hide();
        return;
    }
    m_confirmationCorner->setActiveDialog(dialog);
    repositionOverlays();
}

void ViewportOverlayController::onTaskDialogClosed()
{
    if (m_selectionFilterBar) {
        m_selectionFilterBar->setSuspended(m_inSketchEdit || Control().activeDialog() != nullptr);
    }
    if (m_confirmationCorner) {
        m_confirmationCorner->setActiveDialog(Control().activeDialog());
    }
    refreshErrorAssistant(m_activeView ? m_activeView->getAppDocument() : nullptr);
    repositionOverlays();
}

void ViewportOverlayController::refreshHeadsUpBar()
{
    if (!m_headsUpBar) {
        return;
    }
    if (!m_showHeadsUpBar || !m_activeView) {
        m_headsUpBar->setMode(HeadsUpViewBar::Mode::Hidden);
        return;
    }

    if (isView3D(m_activeView)) {
        m_headsUpBar->setMode(HeadsUpViewBar::Mode::View3D);
    }
    else if (isDrawingView(m_activeView)) {
        m_headsUpBar->setMode(HeadsUpViewBar::Mode::Drawing2D);
    }
    else {
        m_headsUpBar->setMode(HeadsUpViewBar::Mode::Hidden);
    }
}

void ViewportOverlayController::refreshConfirmationCorner()
{
    if (!m_confirmationCorner) {
        return;
    }
    if (!m_showConfirmationCorner || !m_activeView
        || (!isView3D(m_activeView) && !isDrawingView(m_activeView))) {
        m_confirmationCorner->hide();
        return;
    }
    m_confirmationCorner->setActiveDialog(Control().activeDialog());
}

void ViewportOverlayController::refreshSelectionBreadcrumbs()
{
    if (!m_selectionBreadcrumbs) {
        return;
    }
    if (!m_showSelectionBreadcrumbs || !m_activeView || !isView3D(m_activeView)
        || !Selection().hasSelection()) {
        m_selectionBreadcrumbs->clear();
        return;
    }

    const auto sels = Selection().getSelectionEx("*");
    if (sels.empty()) {
        m_selectionBreadcrumbs->clear();
        return;
    }

    const SelectionObject& primary = sels.front();
    const App::DocumentObject* obj = primary.getObject();
    if (!obj || !obj->getDocument()) {
        m_selectionBreadcrumbs->clear();
        return;
    }

    // Walk up container hierarchy (Part / Assembly / Body -> Feature)
    std::vector<const App::DocumentObject*> chain;
    std::set<const App::DocumentObject*> visited;
    const App::DocumentObject* cursor = obj;
    for (int depth = 0; cursor && depth < 6; ++depth) {
        if (!visited.insert(cursor).second) {
            break;
        }
        chain.push_back(cursor);
        cursor = App::GeoFeatureGroupExtension::getGroupOfObject(cursor);
    }
    std::reverse(chain.begin(), chain.end());

    const std::string docName = obj->getDocument()->getName();
    auto iconForObj = [](const App::DocumentObject* docObj) -> QIcon {
        if (!docObj || !Application::Instance) {
            return {};
        }
        if (ViewProvider* vp = Application::Instance->getViewProvider(docObj)) {
            return vp->getIcon();
        }
        return {};
    };

    const auto& subNames = primary.getSubNames();
    std::string subElement;
    if (!subNames.empty() && !subNames.front().empty()) {
        subElement = subNames.front();
        // Keep only the terminal sub-element token (e.g. "Face6" from "Pad.Face6")
        if (const auto dotPos = subElement.rfind('.'); dotPos != std::string::npos) {
            subElement = subElement.substr(dotPos + 1);
        }
    }

    std::vector<BreadcrumbNode> nodes;
    nodes.reserve(chain.size() + 2);
    for (std::size_t i = 0; i < chain.size(); ++i) {
        const App::DocumentObject* item = chain[i];
        BreadcrumbNode node;
        node.label = QString::fromUtf8(item->Label.getValue());
        node.icon = iconForObj(item);
        node.documentName = docName;
        node.objectName = item->getNameInDocument();
        node.isSelected = (i + 1 == chain.size()) && subElement.empty();
        nodes.push_back(std::move(node));
    }

    // Expose driving Sketch ("Profile" link) right beside the feature for 1-click access.
    if (const App::Property* profileProp = obj->getPropertyByName("Profile")) {
        const App::DocumentObject* sketchObj = nullptr;
        if (const auto* linkSub = dynamic_cast<const App::PropertyLinkSub*>(profileProp)) {
            sketchObj = linkSub->getValue();
        }
        else if (const auto* link = dynamic_cast<const App::PropertyLink*>(profileProp)) {
            sketchObj = link->getValue();
        }
        if (sketchObj && sketchObj != obj && !visited.contains(sketchObj)) {
            BreadcrumbNode sketchNode;
            sketchNode.label = QString::fromUtf8(sketchObj->Label.getValue());
            sketchNode.icon = iconForObj(sketchObj);
            sketchNode.documentName = docName;
            sketchNode.objectName = sketchObj->getNameInDocument();
            sketchNode.isSelected = false;
            nodes.push_back(std::move(sketchNode));
        }
    }

    if (!subElement.empty()) {
        BreadcrumbNode subNode;
        subNode.label = QString::fromUtf8(subElement.c_str());
        subNode.documentName = docName;
        subNode.objectName = obj->getNameInDocument();
        subNode.subElement = subNames.front();
        subNode.isSelected = true;
        nodes.push_back(std::move(subNode));
    }

    m_selectionBreadcrumbs->setBreadcrumbs(nodes);
    repositionOverlays();
}

void ViewportOverlayController::refreshErrorAssistant(const App::Document* doc)
{
    if (!m_errorAssistantBanner) {
        return;
    }
    if (!isModernOverlaysEnabled() || m_inSketchEdit || Control().activeDialog() != nullptr
        || !m_activeView || (!isView3D(m_activeView) && !isDrawingView(m_activeView))) {
        m_errorAssistantBanner->hide();
        return;
    }

    const App::Document* targetDoc = doc ? doc : m_activeView->getAppDocument();
    if (!targetDoc) {
        targetDoc = App::GetApplication().getActiveDocument();
    }
    if (!targetDoc) {
        m_errorAssistantBanner->clearError();
        return;
    }

    const auto& objs = targetDoc->getObjects();
    const App::DocumentObject* failingObj = nullptr;
    for (auto it = objs.rbegin(); it != objs.rend(); ++it) {
        const App::DocumentObject* obj = *it;
        if (obj && obj->isError()) {
            const char* status = obj->getStatusString();
            if (status && status[0] != '\0') {
                failingObj = obj;
                break;
            }
        }
    }

    if (!failingObj) {
        m_errorAssistantBanner->clearError();
        return;
    }

    m_errorAssistantBanner->showErrorForObject(
        QString::fromUtf8(targetDoc->getName()),
        QString::fromUtf8(failingObj->getNameInDocument()),
        QString::fromUtf8(failingObj->Label.getValue()),
        QString::fromUtf8(failingObj->getTypeId().getName()),
        QString::fromUtf8(failingObj->getStatusString())
    );
    repositionOverlays();
}

void ViewportOverlayController::handleErrorAssistantFix(
    const QString& docName,
    const QString& objName,
    int actionKindInt
)
{
    App::Document* doc = App::GetApplication().getDocument(docName.toUtf8().constData());
    if (!doc) {
        return;
    }
    App::DocumentObject* obj = doc->getObject(objName.toUtf8().constData());
    if (!obj) {
        return;
    }
    Gui::Document* gdoc
        = Application::Instance ? Application::Instance->getDocument(doc) : nullptr;
    const auto actionKind = static_cast<ErrorAssistantBanner::ActionKind>(actionKindInt);

    auto editObject = [gdoc](App::DocumentObject* target) {
        if (!gdoc || !target) {
            return;
        }
        if (auto* vp = dynamic_cast<ViewProviderDocumentObject*>(gdoc->getViewProvider(target))) {
            gdoc->setEdit(vp);
        }
    };

    switch (actionKind) {
        case ErrorAssistantBanner::ActionKind::OpenSketchHighlightGaps: {
            App::GetApplication()
                .GetParameterGroupByPath("User parameter:BaseApp/Preferences/Mod/Sketcher/General")
                ->SetBool("ShowSketchGapDiagnostics", true);
            App::DocumentObject* sketchTarget = obj;
            const Base::Type sketchType = Base::Type::fromName("Sketcher::SketchObject");
            if (!sketchType.isBad() && !obj->isDerivedFrom(sketchType)) {
                if (auto* profLink = dynamic_cast<App::PropertyLinkSub*>(
                        obj->getPropertyByName("Profile")
                    )) {
                    if (App::DocumentObject* linked = profLink->getValue()) {
                        sketchTarget = linked;
                    }
                }
                else if (auto* baseLink = dynamic_cast<App::PropertyLink*>(
                             obj->getPropertyByName("Profile")
                         )) {
                    if (App::DocumentObject* linked = baseLink->getValue()) {
                        sketchTarget = linked;
                    }
                }
            }
            if (m_errorAssistantBanner) {
                m_errorAssistantBanner->hide();
            }
            editObject(sketchTarget);
            break;
        }
        case ErrorAssistantBanner::ActionKind::EnableAllowCompound: {
            const Base::Type bodyType = Base::Type::fromName("PartDesign::Body");
            App::DocumentObject* bodyObj = nullptr;
            if (!bodyType.isBad() && obj->isDerivedFrom(bodyType)) {
                bodyObj = obj;
            }
            else if (!bodyType.isBad()) {
                for (App::DocumentObject* parentObj : obj->getInList()) {
                    if (parentObj && parentObj->isDerivedFrom(bodyType)) {
                        bodyObj = parentObj;
                        break;
                    }
                }
            }
            if (bodyObj) {
                if (auto* allowProp = dynamic_cast<App::PropertyBool*>(
                        bodyObj->getPropertyByName("AllowCompound")
                    )) {
                    doc->openTransaction("Enable Allow Compound");
                    allowProp->setValue(true);
                    doc->recompute();
                    doc->commitTransaction();
                }
            }
            break;
        }
        case ErrorAssistantBanner::ActionKind::MoveIntoActiveBody: {
            const Base::Type bodyType = Base::Type::fromName("PartDesign::Body");
            App::DocumentObject* bodyObj = nullptr;
            if (m_activeView) {
                bodyObj = m_activeView->getActiveObject<App::DocumentObject*>("pdbody");
            }
            if (!bodyObj && !bodyType.isBad()) {
                for (App::DocumentObject* candidate : doc->getObjects()) {
                    if (candidate && candidate->isDerivedFrom(bodyType)) {
                        bodyObj = candidate;
                        break;
                    }
                }
            }
            if (bodyObj && bodyObj != obj) {
                if (auto* grp = bodyObj->getExtensionByType<App::GroupExtension>(true)) {
                    doc->openTransaction("Move object into Body");
                    grp->addObject(obj);
                    doc->recompute();
                    doc->commitTransaction();
                }
            }
            break;
        }
        case ErrorAssistantBanner::ActionKind::OpenReferenceRepair: {
            Selection().clearSelection();
            Selection().addSelection(doc->getName(), obj->getNameInDocument());
            if (Application::Instance) {
                Application::Instance->commandManager().runCommandByName("Part_RepairReferences");
            }
            break;
        }
        case ErrorAssistantBanner::ActionKind::EditDressUpFeature:
        case ErrorAssistantBanner::ActionKind::SelectConflictingSketch:
        case ErrorAssistantBanner::ActionKind::EditFeature:
            if (m_errorAssistantBanner) {
                m_errorAssistantBanner->hide();
            }
            editObject(obj);
            break;
        case ErrorAssistantBanner::ActionKind::None:
            break;
    }
}

void ViewportOverlayController::repositionOverlays()
{
    if (!m_activeView || !m_mdiArea) {
        return;
    }

    const QPoint topLeft = m_activeView->mapTo(m_mdiArea, QPoint(0, 0));
    const QRect viewRect(topLeft, m_activeView->size());

    int topStackOffset = 10;
    if (m_headsUpBar && !m_headsUpBar->isHidden()) {
        m_headsUpBar->updateGeometryInRect(viewRect);
        topStackOffset = m_headsUpBar->geometry().bottom() - viewRect.top() + 6;
    }
    if (m_isolateOverlayBar && !m_isolateOverlayBar->isHidden()) {
        m_isolateOverlayBar->updateGeometryInRect(viewRect, topStackOffset);
        topStackOffset = m_isolateOverlayBar->geometry().bottom() - viewRect.top() + 6;
    }
    if (m_errorAssistantBanner && !m_errorAssistantBanner->isHidden()) {
        m_errorAssistantBanner->updateGeometryInRect(viewRect, topStackOffset);
        topStackOffset = m_errorAssistantBanner->geometry().bottom() - viewRect.top() + 6;
    }
    if (m_liveSectionOverlay && !m_liveSectionOverlay->isHidden()) {
        m_liveSectionOverlay->updateGeometryInRect(viewRect, topStackOffset);
    }
    if (m_selectionBreadcrumbs && !m_selectionBreadcrumbs->isHidden()) {
        QRect crumbsRect = viewRect;
        m_selectionBreadcrumbs->updateGeometryInRect(crumbsRect);
        if (!m_selectionBreadcrumbs->isPinnedNearCursor() && m_headsUpBar && !m_headsUpBar->isHidden()
            && m_selectionBreadcrumbs->geometry().right() + 12 > m_headsUpBar->geometry().left()) {
            crumbsRect.setTop(m_headsUpBar->geometry().bottom() + 6);
            m_selectionBreadcrumbs->updateGeometryInRect(crumbsRect);
        }
    }

    // Compute right-safe rect that avoids overlaid right-edge docks
    QRect rightSafeRect = viewRect;
    if (m_mainWindow) {
        const QPoint mdiTopLeftGlobal = m_mdiArea->mapToGlobal(QPoint(0, 0));
        for (QDockWidget* dock : m_mainWindow->findChildren<QDockWidget*>()) {
            if (!dock || !dock->isVisible() || dock->isFloating()) {
                continue;
            }
            const QPoint dockTopLeftMdi = dock->mapToGlobal(QPoint(0, 0)) - mdiTopLeftGlobal;
            const QRect dockRect(dockTopLeftMdi, dock->size());
            if (dockRect.intersects(viewRect) && dockRect.left() > viewRect.center().x()
                && dockRect.right() >= viewRect.right() - 24) {
                rightSafeRect.setRight(std::min(rightSafeRect.right(), dockRect.left() - 6));
            }
        }
    }

    if (m_confirmationCorner && !m_confirmationCorner->isHidden()) {
        const bool overlapsNaviCube = rightSafeRect.right() > viewRect.right() - 155;
        const bool avoidCube = isView3D(m_activeView) && isTopRightNaviCubeVisible()
            && overlapsNaviCube;
        m_confirmationCorner->updateGeometryInRect(rightSafeRect, avoidCube);
    }

    if (m_appearanceSwatchPanel && !m_appearanceSwatchPanel->isHidden()) {
        const bool overlapsNaviCube = rightSafeRect.right() > viewRect.right() - 155;
        const bool avoidCube = isView3D(m_activeView) && isTopRightNaviCubeVisible()
            && overlapsNaviCube;
        const int topOff = avoidCube ? 156 : 16;
        m_appearanceSwatchPanel->updateGeometryInRect(rightSafeRect, topOff);
    }

    if (m_quickMeasureHud && !m_quickMeasureHud->isHidden()) {
        m_quickMeasureHud->updateGeometryInRect(rightSafeRect);
    }

    if (m_selectionFilterBar && !m_selectionFilterBar->isHidden()) {
        m_selectionFilterBar->updateGeometryInRect(viewRect);
        if (m_quickMeasureHud && !m_quickMeasureHud->isHidden()) {
            const QRect qmRect = m_quickMeasureHud->geometry();
            QRect sfRect = m_selectionFilterBar->geometry();
            if (sfRect.right() + 10 > qmRect.left()) {
                const int shiftedX = std::max(viewRect.left() + 8, qmRect.left() - sfRect.width() - 10);
                sfRect.moveLeft(shiftedX);
                m_selectionFilterBar->setGeometry(sfRect);
            }
        }
    }
}

void ViewportOverlayController::onQuickMeasureChanged(
    const QString& summary,
    const QStringList& details
)
{
    if (!m_quickMeasureHud) {
        return;
    }
    if (!m_showQuickMeasureHud || !m_activeView || !isView3D(m_activeView)
        || summary.trimmed().isEmpty()) {
        m_quickMeasureHud->clearMeasurement();
        return;
    }
    m_quickMeasureHud->setMeasurement(summary, details);
    repositionOverlays();
}

void ViewportOverlayController::onSelectionChanged(const SelectionChanges& msg)
{
    if (msg.Type == SelectionChanges::AddSelection || msg.Type == SelectionChanges::RmvSelection
        || msg.Type == SelectionChanges::SetSelection || msg.Type == SelectionChanges::ClrSelection) {
        refreshSelectionBreadcrumbs();
    }

    if (msg.Type == SelectionChanges::ClrSelection && m_quickMeasureHud) {
        m_quickMeasureHud->clearMeasurement();
    }

    if (!m_showContextMiniToolbar || !m_miniToolbar) {
        return;
    }

    if (msg.Type == SelectionChanges::ClrSelection) {
        m_selectionPendingMiniBar = false;
        m_miniToolbar->dismiss();
        return;
    }

    if (msg.Type == SelectionChanges::RmvSelection) {
        if (!Selection().hasSelection()) {
            m_selectionPendingMiniBar = false;
            m_miniToolbar->dismiss();
        }
        return;
    }

    if (msg.Type == SelectionChanges::AddSelection || msg.Type == SelectionChanges::SetSelection) {
        m_selectionPendingMiniBar = true;
    }
}

void ViewportOverlayController::maybeShowMiniToolbar(const QPoint& globalPos)
{
    m_selectionPendingMiniBar = false;
    if (!m_showContextMiniToolbar || !m_miniToolbar || !Selection().hasSelection()) {
        return;
    }
    // Avoid popping over an active task dialog edit session (e.g., picking references).
    if (Control().activeDialog() != nullptr) {
        return;
    }

    const auto commands
        = ContextActionRegistry::instance().resolveMiniToolbarCommands(m_activeWorkbench);
    if (!commands.empty()) {
        m_miniToolbar->showForCommands(commands, globalPos);
    }
    else {
        m_miniToolbar->dismiss();
    }
}

void ViewportOverlayController::triggerShortcutBarAtCursor()
{
    if (!m_enableShortcutBar || !m_shortcutPopup || !m_activeView) {
        return;
    }
    if (!isView3D(m_activeView) && !isDrawingView(m_activeView)) {
        return;
    }

    const std::string contextId = ContextActionRegistry::shortcutContextForState(
        m_activeWorkbench,
        m_inSketchEdit,
        isDrawingView(m_activeView)
    );
    const auto commands = ContextActionRegistry::instance().resolveShortcutBarCommands(contextId);
    if (!commands.empty()) {
        if (m_miniToolbar) {
            m_miniToolbar->dismiss();
        }
        m_shortcutPopup->showForContext(
            displayNameForShortcutContext(contextId),
            commands,
            QCursor::pos()
        );
    }
}

void ViewportOverlayController::triggerCommandSearch(const QPoint& anchorGlobalPos)
{
    if (!m_commandSearchPopup) {
        return;
    }
    if (m_miniToolbar) {
        m_miniToolbar->dismiss();
    }
    if (m_shortcutPopup && m_shortcutPopup->isVisible()) {
        m_shortcutPopup->hide();
    }
    if (m_viewOrientationPopover && m_viewOrientationPopover->isVisible()) {
        m_viewOrientationPopover->dismiss();
    }
    m_commandSearchPopup->openAt(anchorGlobalPos);
}

void ViewportOverlayController::triggerViewOrientationPopover(const QPoint& anchorGlobalPos)
{
    if (!m_viewOrientationPopover) {
        return;
    }
    MDIView* view = resolveCurrentView();
    if (!isView3D(view)) {
        return;
    }
    if (m_activeView != view) {
        attachToView(view);
        refreshHeadsUpBar();
        repositionOverlays();
    }
    if (m_miniToolbar) {
        m_miniToolbar->dismiss();
    }
    if (m_shortcutPopup && m_shortcutPopup->isVisible()) {
        m_shortcutPopup->hide();
    }
    const QPoint pos = anchorGlobalPos.isNull() ? QCursor::pos() : anchorGlobalPos;
    m_viewOrientationPopover->showAt(pos);
}

bool ViewportOverlayController::toggleLiveSectionView()
{
    if (!m_liveSectionOverlay) {
        return false;
    }
    MDIView* view = resolveCurrentView();
    auto* view3d = freecad_cast<View3DInventor*>(view);
    if (!view3d) {
        return false;
    }
    if (m_activeView != view) {
        attachToView(view);
        refreshHeadsUpBar();
    }
    m_liveSectionOverlay->toggle(view3d);
    repositionOverlays();
    return true;
}

void ViewportOverlayController::toggleSelectionFilterBar()
{
    if (!m_selectionFilterBar) {
        return;
    }
    MDIView* view = resolveCurrentView();
    if (!isView3D(view)) {
        return;
    }
    if (m_activeView != view) {
        attachToView(view);
        refreshHeadsUpBar();
    }
    if (m_selectionFilterBar->isVisible()) {
        m_selectionFilterBar->clearFilter();
        m_selectionFilterBar->hide();
    }
    else {
        m_selectionFilterBar->setSuspended(m_inSketchEdit || Control().activeDialog() != nullptr);
        m_selectionFilterBar->show();
        m_selectionFilterBar->raise();
        repositionOverlays();
    }
}

void ViewportOverlayController::toggleAppearancesPanel()
{
    if (!m_appearanceSwatchPanel) {
        return;
    }
    MDIView* view = resolveCurrentView();
    if (!isView3D(view)) {
        return;
    }
    if (m_activeView != view) {
        attachToView(view);
        refreshHeadsUpBar();
    }
    m_appearanceSwatchPanel->setOpen(!m_appearanceSwatchPanel->isOpen());
    repositionOverlays();
}

bool ViewportOverlayController::isIsolating() const
{
    return m_isolating;
}

bool ViewportOverlayController::isolateSelection()
{
    // If already isolating, restore cleanly first so nested isolates never corrupt snapshots
    if (m_isolating) {
        exitIsolate();
    }

    auto sels = Selection().getSelectionEx();
    if (sels.empty()) {
        return false;
    }

    App::Document* appDoc = nullptr;
    std::set<App::DocumentObject*> isolatedSet;
    for (auto& sel : sels) {
        App::DocumentObject* obj = sel.getObject();
        if (!obj || !obj->getDocument()) {
            continue;
        }
        if (!appDoc) {
            appDoc = obj->getDocument();
        }
        if (obj->getDocument() != appDoc) {
            continue;
        }
        App::DocumentObject* owner = resolveHideableOwner(obj);
        if (owner) {
            isolatedSet.insert(owner);
        }
    }

    if (!appDoc || isolatedSet.empty()) {
        return false;
    }

    Gui::Document* guiDoc = Application::Instance
        ? Application::Instance->getDocument(appDoc)
        : nullptr;
    if (!guiDoc) {
        return false;
    }

    // Collect ancestor container groups (Part / Assembly / Group) of isolated objects so they stay visible
    std::set<App::DocumentObject*> ancestorSet;
    std::vector<App::DocumentObject*> stack(isolatedSet.begin(), isolatedSet.end());
    while (!stack.empty()) {
        App::DocumentObject* cur = stack.back();
        stack.pop_back();
        for (App::DocumentObject* parent : cur->getInList()) {
            if (!parent || ancestorSet.contains(parent)) {
                continue;
            }
            if (parent->hasExtension(App::GeoFeatureGroupExtension::getExtensionClassTypeId())
                || parent->hasExtension(App::GroupExtension::getExtensionClassTypeId())) {
                ancestorSet.insert(parent);
                stack.push_back(parent);
            }
        }
    }

    // Also keep internal children of isolated Bodies/Containers untouched
    std::set<App::DocumentObject*> descendantSet;
    for (App::DocumentObject* iso : isolatedSet) {
        if (auto* grp = iso->getExtensionByType<App::GroupExtension>(true)) {
            for (App::DocumentObject* child : grp->getAllChildren()) {
                if (child) {
                    descendantSet.insert(child);
                }
            }
        }
    }

    m_isolateSnapshots.clear();
    const std::string docName = appDoc->getName();

    for (App::DocumentObject* obj : appDoc->getObjects()) {
        if (!obj || isOriginOrHelperObject(obj)) {
            continue;
        }
        auto* vp = freecad_cast<ViewProviderDocumentObject*>(guiDoc->getViewProvider(obj));
        if (!vp) {
            continue;
        }
        // Skip internal features belonging to a PartDesign::Body — controlling the Body controls them
        if (resolveHideableOwner(obj) != obj && !isolatedSet.contains(obj)) {
            continue;
        }

        IsolateSnapshot snap;
        snap.docName = docName;
        snap.objName = obj->getNameInDocument();
        snap.wasVisible = vp->isShow();
        snap.isIsolated = isolatedSet.contains(obj) || descendantSet.contains(obj);
        snap.isAncestor = ancestorSet.contains(obj);
        if (auto* tProp = dynamic_cast<App::PropertyPercent*>(vp->getPropertyByName("Transparency"))) {
            snap.hasTransparency = true;
            snap.origTransparency = static_cast<int>(tProp->getValue());
        }
        m_isolateSnapshots.push_back(std::move(snap));
    }

    m_isolating = true;
    m_isolateMode = IsolateOverlayBar::ContextMode::Hidden;
    applyIsolateMode(m_isolateMode);

    if (m_isolateOverlayBar) {
        m_isolateOverlayBar->showIsolating(static_cast<int>(isolatedSet.size()), m_isolateMode);
        repositionOverlays();
    }
    return true;
}

void ViewportOverlayController::setIsolateContextMode(IsolateOverlayBar::ContextMode mode)
{
    if (!m_isolating) {
        return;
    }
    m_isolateMode = mode;
    applyIsolateMode(mode);
}

void ViewportOverlayController::applyIsolateMode(IsolateOverlayBar::ContextMode mode)
{
    if (!Application::Instance) {
        return;
    }
    for (const auto& snap : m_isolateSnapshots) {
        App::Document* appDoc = App::GetApplication().getDocument(snap.docName.c_str());
        if (!appDoc) {
            continue;
        }
        App::DocumentObject* obj = appDoc->getObject(snap.objName.c_str());
        if (!obj) {
            continue;
        }
        Gui::Document* guiDoc = Application::Instance->getDocument(appDoc);
        auto* vp = guiDoc ? freecad_cast<ViewProviderDocumentObject*>(guiDoc->getViewProvider(obj))
                          : nullptr;
        if (!vp) {
            continue;
        }

        if (snap.isIsolated || snap.isAncestor) {
            vp->Visibility.setValue(true);
            if (snap.hasTransparency) {
                if (auto* tProp
                    = dynamic_cast<App::PropertyPercent*>(vp->getPropertyByName("Transparency"))) {
                    tProp->setValue(snap.origTransparency);
                }
            }
        }
        else if (mode == IsolateOverlayBar::ContextMode::Hidden) {
            vp->Visibility.setValue(false);
            if (snap.hasTransparency) {
                if (auto* tProp
                    = dynamic_cast<App::PropertyPercent*>(vp->getPropertyByName("Transparency"))) {
                    tProp->setValue(snap.origTransparency);
                }
            }
        }
        else {
            // Transparent mode: restore previously-visible context objects at high transparency
            vp->Visibility.setValue(snap.wasVisible);
            if (snap.wasVisible && snap.hasTransparency) {
                if (auto* tProp
                    = dynamic_cast<App::PropertyPercent*>(vp->getPropertyByName("Transparency"))) {
                    tProp->setValue(std::max(snap.origTransparency, kIsolateContextTransparency));
                }
            }
        }
    }
}

void ViewportOverlayController::exitIsolate()
{
    if (!m_isolating) {
        return;
    }

    if (Application::Instance) {
        for (const auto& snap : m_isolateSnapshots) {
            App::Document* appDoc = App::GetApplication().getDocument(snap.docName.c_str());
            if (!appDoc) {
                continue;
            }
            App::DocumentObject* obj = appDoc->getObject(snap.objName.c_str());
            if (!obj) {
                continue;
            }
            Gui::Document* guiDoc = Application::Instance->getDocument(appDoc);
            auto* vp = guiDoc
                ? freecad_cast<ViewProviderDocumentObject*>(guiDoc->getViewProvider(obj))
                : nullptr;
            if (!vp) {
                continue;
            }
            vp->Visibility.setValue(snap.wasVisible);
            if (snap.hasTransparency) {
                if (auto* tProp
                    = dynamic_cast<App::PropertyPercent*>(vp->getPropertyByName("Transparency"))) {
                    tProp->setValue(snap.origTransparency);
                }
            }
        }
    }

    m_isolateSnapshots.clear();
    m_isolating = false;
    if (m_isolateOverlayBar) {
        m_isolateOverlayBar->dismiss();
    }
}

bool ViewportOverlayController::hoverHideUnderCursor()
{
    if (!Application::Instance) {
        return false;
    }
    const auto& pre = Selection().getPreselection();
    App::DocumentObject* target = pre.Object.getObject();
    if (!target) {
        // Fallback to first selected object if nothing is actively preselected
        auto sels = Selection().getSelectionEx();
        if (!sels.empty()) {
            target = sels.front().getObject();
        }
    }
    target = resolveHideableOwner(target);
    if (!target || !target->getDocument()) {
        return false;
    }

    Gui::Document* guiDoc = Application::Instance->getDocument(target->getDocument());
    auto* vp = guiDoc ? freecad_cast<ViewProviderDocumentObject*>(guiDoc->getViewProvider(target))
                      : nullptr;
    if (!vp || !vp->isShow()) {
        return false;
    }

    vp->Visibility.setValue(false);
    Selection().rmvPreselect();
    m_hoverHiddenStack.emplace_back(target->getDocument()->getName(), target->getNameInDocument());
    return true;
}

bool ViewportOverlayController::restoreLastHoverHidden()
{
    if (!Application::Instance) {
        return false;
    }
    while (!m_hoverHiddenStack.empty()) {
        auto [docName, objName] = m_hoverHiddenStack.back();
        m_hoverHiddenStack.pop_back();
        App::Document* appDoc = App::GetApplication().getDocument(docName.c_str());
        if (!appDoc) {
            continue;
        }
        App::DocumentObject* obj = appDoc->getObject(objName.c_str());
        if (!obj) {
            continue;
        }
        Gui::Document* guiDoc = Application::Instance->getDocument(appDoc);
        auto* vp = guiDoc ? freecad_cast<ViewProviderDocumentObject*>(guiDoc->getViewProvider(obj))
                          : nullptr;
        if (vp) {
            vp->Visibility.setValue(true);
            return true;
        }
    }
    return false;
}

bool ViewportOverlayController::eventFilter(QObject* watched, QEvent* event)
{
    if (!event) {
        return false;
    }

    // Handle global Command Search (Alt+C / Ctrl+K) and View Orientation Popover (Shift+Space)
    if (event->type() == QEvent::KeyPress) {
        auto* ke = static_cast<QKeyEvent*>(event);
        const bool isAltC = (ke->key() == Qt::Key_C && ke->modifiers() == Qt::AltModifier);
        const bool isCtrlK = (ke->key() == Qt::Key_K && ke->modifiers() == Qt::ControlModifier);
        if ((isAltC || isCtrlK) && !ke->isAutoRepeat() && !isTextInputFocused()) {
            triggerCommandSearch();
            return true;
        }
        const bool isShiftSpace
            = (ke->key() == Qt::Key_Space && ke->modifiers() == Qt::ShiftModifier);
        if (isShiftSpace && !ke->isAutoRepeat() && !isTextInputFocused()
            && isView3D(resolveCurrentView())) {
            triggerViewOrientationPopover();
            return true;
        }
        const bool isAltF = (ke->key() == Qt::Key_F && ke->modifiers() == Qt::AltModifier);
        if (isAltF && !ke->isAutoRepeat() && !isTextInputFocused()
            && isView3D(resolveCurrentView())) {
            toggleSelectionFilterBar();
            return true;
        }
    }

    // Do not intercept non-shortcut MainWindow mouse/resize events
    if (watched == m_mainWindow) {
        return QObject::eventFilter(watched, event);
    }

    switch (event->type()) {
        case QEvent::Resize:
        case QEvent::Move:
        case QEvent::Show:
            repositionOverlays();
            break;

        case QEvent::MouseButtonPress: {
            auto* me = static_cast<QMouseEvent*>(event);
            m_mousePressGlobalPos = me->globalPosition().toPoint();
            if (m_miniToolbar) {
                m_miniToolbar->dismiss();
            }
            if (m_enableMouseGestures && m_mouseGestureWheel
                && (watched == m_watchedViewport || watched == m_activeView)
                && me->button() == Qt::RightButton && me->buttons() == Qt::RightButton
                && me->modifiers() == Qt::NoModifier
                && (isView3D(m_activeView) || isDrawingView(m_activeView))) {
                m_rightDragPending = true;
                m_suppressNextContextMenu = false;
                m_rightPressGlobalPos = me->globalPosition().toPoint();
            }
            else if (me->button() != Qt::RightButton) {
                m_rightDragPending = false;
                if (m_mouseGestureWheel && m_mouseGestureWheel->isGestureActive()) {
                    m_mouseGestureWheel->cancelGesture();
                }
            }
            break;
        }

        case QEvent::MouseMove: {
            if (m_rightDragPending && m_mouseGestureWheel) {
                auto* me = static_cast<QMouseEvent*>(event);
                if (!(me->buttons() & Qt::RightButton)) {
                    m_rightDragPending = false;
                    m_mouseGestureWheel->cancelGesture();
                    break;
                }
                const QPoint curGlobal = me->globalPosition().toPoint();
                if (m_mouseGestureWheel->isGestureActive()) {
                    m_mouseGestureWheel->updateCursor(curGlobal);
                    return true;
                }
                const QPoint delta = curGlobal - m_rightPressGlobalPos;
                if (delta.x() * delta.x() + delta.y() * delta.y()
                    >= kMouseGestureDragThresholdPx * kMouseGestureDragThresholdPx) {
                    const std::string contextId = ContextActionRegistry::shortcutContextForState(
                        m_activeWorkbench,
                        m_inSketchEdit,
                        isDrawingView(m_activeView)
                    );
                    const auto cmds = MouseGestureWheel::defaultCommandsForContext(
                        contextId,
                        m_mouseGestureCount
                    );
                    m_mouseGestureWheel->beginGesture(m_rightPressGlobalPos, cmds);
                    m_mouseGestureWheel->updateCursor(curGlobal);
                    return true;
                }
            }
            break;
        }

        case QEvent::Wheel:
            if (m_miniToolbar) {
                m_miniToolbar->dismiss();
            }
            break;

        case QEvent::ContextMenu: {
            if (m_suppressNextContextMenu) {
                m_suppressNextContextMenu = false;
                return true;
            }
            break;
        }

        case QEvent::MouseButtonRelease: {
            auto* me = static_cast<QMouseEvent*>(event);
            if (me->button() == Qt::RightButton && m_rightDragPending) {
                m_rightDragPending = false;
                if (m_mouseGestureWheel && m_mouseGestureWheel->isGestureActive()) {
                    const std::string cmdName
                        = m_mouseGestureWheel->finishGesture(me->globalPosition().toPoint());
                    m_suppressNextContextMenu = true;
                    if (!cmdName.empty() && Application::Instance) {
                        QTimer::singleShot(0, this, [cmdName]() {
                            if (Application::Instance) {
                                Application::Instance->commandManager().runCommandByName(
                                    cmdName.c_str()
                                );
                            }
                        });
                    }
                    return true;
                }
            }
            if (me->button() == Qt::LeftButton && m_showContextMiniToolbar) {
                const QPoint releasePos = me->globalPosition().toPoint();
                if ((releasePos - m_mousePressGlobalPos).manhattanLength() <= kClickDragThresholdPx) {
                    QTimer::singleShot(0, this, [this, releasePos]() {
                        if (m_selectionPendingMiniBar) {
                            maybeShowMiniToolbar(releasePos);
                        }
                    });
                }
                else {
                    m_selectionPendingMiniBar = false;
                }
            }
            break;
        }

        case QEvent::KeyPress: {
            auto* ke = static_cast<QKeyEvent*>(event);
            if (ke->key() == Qt::Key_Escape) {
                if (m_mouseGestureWheel && m_mouseGestureWheel->isGestureActive()) {
                    m_rightDragPending = false;
                    m_mouseGestureWheel->cancelGesture();
                    return true;
                }
                if (m_selectionFilterBar
                    && m_selectionFilterBar->activeFilter() != SelectionFilterBar::FilterMode::All
                    && !m_inSketchEdit && !Control().activeDialog()) {
                    m_selectionFilterBar->clearFilter();
                    return true;
                }
                if (m_miniToolbar && m_miniToolbar->isVisible()) {
                    m_miniToolbar->dismiss();
                    break;
                }
            }
            if (ke->modifiers() == Qt::NoModifier && !ke->isAutoRepeat() && isView3D(m_activeView)
                && !m_inSketchEdit && !isTextInputFocused() && !Control().activeDialog()
                && m_selectionFilterBar) {
                auto triggerFilter = [this](SelectionFilterBar::FilterMode mode) {
                    m_selectionFilterBar->setSuspended(false);
                    m_selectionFilterBar->toggleFilterMode(mode);
                    if (m_selectionFilterBar->activeFilter() != SelectionFilterBar::FilterMode::All
                        && !m_selectionFilterBar->isVisible()) {
                        m_selectionFilterBar->show();
                        m_selectionFilterBar->raise();
                        repositionOverlays();
                    }
                };
                if (ke->key() == Qt::Key_E) {
                    triggerFilter(SelectionFilterBar::FilterMode::Edges);
                    return true;
                }
                if (ke->key() == Qt::Key_X) {
                    triggerFilter(SelectionFilterBar::FilterMode::Faces);
                    return true;
                }
                if (ke->key() == Qt::Key_B) {
                    triggerFilter(SelectionFilterBar::FilterMode::Bodies);
                    return true;
                }
                if (ke->key() == Qt::Key_V && m_selectionFilterBar->isVisible()) {
                    triggerFilter(SelectionFilterBar::FilterMode::Vertices);
                    return true;
                }
            }
            if (ke->key() == Qt::Key_S && ke->modifiers() == Qt::NoModifier && !ke->isAutoRepeat()
                && m_enableShortcutBar && !isTextInputFocused()) {
                triggerShortcutBarAtCursor();
                return true;
            }
            if (ke->key() == Qt::Key_QuoteLeft && ke->modifiers() == Qt::NoModifier
                && !ke->isAutoRepeat() && isView3D(m_activeView) && !isTextInputFocused()) {
                if (Application::Instance) {
                    Application::Instance->commandManager().runCommandByName("Std_ClarifySelection");
                }
                return true;
            }
            if (ke->key() == Qt::Key_Y && ke->modifiers() == Qt::NoModifier && !ke->isAutoRepeat()
                && isView3D(m_activeView) && !m_inSketchEdit && !isTextInputFocused()) {
                if (hoverHideUnderCursor()) {
                    return true;
                }
            }
            if (ke->key() == Qt::Key_Y && ke->modifiers() == Qt::ShiftModifier && !ke->isAutoRepeat()
                && isView3D(m_activeView) && !m_inSketchEdit && !isTextInputFocused()) {
                if (restoreLastHoverHidden()) {
                    return true;
                }
            }
            if (ke->key() == Qt::Key_D && ke->modifiers() == Qt::NoModifier && !ke->isAutoRepeat()
                && m_showSelectionBreadcrumbs && m_selectionBreadcrumbs && !m_selectionBreadcrumbs->isHidden()
                && m_mdiArea && m_activeView && !isTextInputFocused()) {
                const QPoint topLeft = m_activeView->mapTo(m_mdiArea, QPoint(0, 0));
                const QRect viewRect(topLeft, m_activeView->size());
                const QPoint cursorLocal = m_mdiArea->mapFromGlobal(QCursor::pos());
                m_selectionBreadcrumbs->moveNearPointInRect(cursorLocal, viewRect);
                return true;
            }
            break;
        }

        default:
            break;
    }

    return QObject::eventFilter(watched, event);
}

}  // namespace Gui
