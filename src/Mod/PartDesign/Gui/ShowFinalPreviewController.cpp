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

#include <QCoreApplication>
#include <QEvent>
#include <QToolButton>

#include <Inventor/nodes/SoGroup.h>
#include <Inventor/nodes/SoPickStyle.h>
#include <Inventor/nodes/SoSeparator.h>

#include <App/Document.h>
#include <App/DocumentObject.h>
#include <Base/Converter.h>
#include <Gui/Application.h>
#include <Gui/Document.h>
#include <Gui/MainWindow.h>
#include <Gui/Utilities.h>
#include <Gui/View3DInventor.h>
#include <Gui/View3DInventorViewer.h>
#include <Gui/ViewProviderDocumentObject.h>
#include <Mod/Part/Gui/ViewProviderExt.h>
#include <Mod/Part/Gui/ViewProviderPreviewExtension.h>
#include <Mod/PartDesign/App/Body.h>

#include "ShowFinalPreviewController.h"

namespace PartDesignGui
{

namespace
{

ShowFinalPreviewController* g_showFinalController = nullptr;

// Anchored cleanly beneath the top-right Confirmation Corner (which clears the NaviCube at y=148)
constexpr int kRightMarginPx = 12;
constexpr int kTopOffsetBelowConfirmationPx = 190;

Gui::View3DInventorViewer* findViewerForObject(App::DocumentObject* obj)
{
    if (!Gui::Application::Instance || !obj || !obj->getDocument()) {
        return nullptr;
    }
    Gui::Document* guiDoc = Gui::Application::Instance->getDocument(obj->getDocument());
    if (!guiDoc) {
        return nullptr;
    }
    auto* view = dynamic_cast<Gui::View3DInventor*>(guiDoc->getActiveView());
    if (!view && Gui::getMainWindow()) {
        view = dynamic_cast<Gui::View3DInventor*>(Gui::getMainWindow()->activeWindow());
    }
    return view ? view->getViewer() : nullptr;
}

}  // namespace

void ShowFinalPreviewController::init()
{
    if (!g_showFinalController && Gui::Application::Instance) {
        g_showFinalController = new ShowFinalPreviewController();
        if (auto* app = QCoreApplication::instance()) {
            QObject::connect(app, &QCoreApplication::aboutToQuit, []() {
                ShowFinalPreviewController::shutdown();
            });
        }
    }
}

void ShowFinalPreviewController::shutdown()
{
    if (g_showFinalController) {
        g_showFinalController->clearSession();
        delete g_showFinalController;
        g_showFinalController = nullptr;
    }
}

ShowFinalPreviewController* ShowFinalPreviewController::instance()
{
    return g_showFinalController;
}

ShowFinalPreviewController::ShowFinalPreviewController(QObject* parent)
    : QObject(parent)
{
    if (Gui::Application::Instance) {
        m_connInEdit = Gui::Application::Instance->signalInEdit.connect(
            [this](const Gui::ViewProviderDocumentObject& vp) { onEditStarted(vp); }
        );
        m_connResetEdit = Gui::Application::Instance->signalResetEdit.connect(
            [this](const Gui::ViewProviderDocumentObject&) { onEditEnded(); }
        );
        m_connDeleteDoc = Gui::Application::Instance->signalDeleteDocument.connect(
            [this](const Gui::Document& doc) {
                if (m_snapshot && m_snapshot->body
                    && m_snapshot->body->getDocument() == doc.getDocument()) {
                    clearSession();
                }
            }
        );
    }
}

ShowFinalPreviewController::~ShowFinalPreviewController()
{
    clearSession();
}

bool ShowFinalPreviewController::isMidTreeEditActive() const
{
    return m_snapshot.has_value();
}

bool ShowFinalPreviewController::isGhostVisible() const
{
    return m_ghostVisible && m_ghostRoot != nullptr;
}

QToolButton* ShowFinalPreviewController::toggleButton() const
{
    return m_toggleButton;
}

void ShowFinalPreviewController::onEditStarted(const Gui::ViewProviderDocumentObject& vp)
{
    clearSession();

    App::DocumentObject* editedObj = vp.getObject();
    auto snapshot = Instant3DHelper::captureShowFinalSnapshot(editedObj);
    if (!snapshot) {
        return;
    }

    Gui::View3DInventorViewer* viewer = findViewerForObject(editedObj);
    if (!viewer) {
        return;
    }

    m_snapshot = std::move(snapshot);
    m_viewer = viewer;
    m_viewer->installEventFilter(this);

    ensureToggleButton(viewer);
    positionToggleButton();
}

void ShowFinalPreviewController::onEditEnded()
{
    clearSession();
}

void ShowFinalPreviewController::setGhostVisible(bool visible)
{
    if (!m_snapshot || !m_viewer) {
        m_ghostVisible = false;
        detachGhost();
        return;
    }

    m_ghostVisible = visible;
    if (m_toggleButton && m_toggleButton->isChecked() != visible) {
        m_toggleButton->blockSignals(true);
        m_toggleButton->setChecked(visible);
        m_toggleButton->blockSignals(false);
    }

    if (visible) {
        attachGhost();
    }
    else {
        detachGhost();
    }
}

void ShowFinalPreviewController::toggleGhost()
{
    setGhostVisible(!isGhostVisible());
}

void ShowFinalPreviewController::attachGhost()
{
    detachGhost();

    if (!m_snapshot || !m_viewer) {
        return;
    }
    auto* sceneRoot = dynamic_cast<SoGroup*>(m_viewer->getSceneGraph());
    if (!sceneRoot) {
        return;
    }

    m_ghostRoot = new SoSeparator;
    m_ghostRoot->setName("ShowFinalGhostRoot");
    m_ghostRoot->renderCaching = SoSeparator::OFF;

    auto* pickStyle = new SoPickStyle;
    pickStyle->style = SoPickStyle::UNPICKABLE;
    m_ghostRoot->addChild(pickStyle);

    auto* previewShape = new PartGui::SoPreviewShape;
    previewShape->color.setValue(0.35F, 0.72F, 0.98F);
    previewShape->transparency.setValue(0.76F);
    previewShape->lineWidth.setValue(1.0F);
    previewShape->transform.setValue(
        Base::convertTo<SbMatrix>(m_snapshot->globalPlacement.toMatrix())
    );

    try {
        PartGui::ViewProviderPartExt::setupCoinGeometry(
            m_snapshot->finalShape.getShape(),
            previewShape,
            0.5,
            28.5
        );
    }
    catch (...) {
        m_ghostRoot.reset();
        return;
    }

    m_ghostRoot->addChild(previewShape);
    sceneRoot->addChild(m_ghostRoot);
    m_viewer->redraw();
}

void ShowFinalPreviewController::detachGhost()
{
    if (m_ghostRoot) {
        if (m_viewer) {
            if (auto* sceneRoot = dynamic_cast<SoGroup*>(m_viewer->getSceneGraph())) {
                if (sceneRoot->findChild(m_ghostRoot) >= 0) {
                    sceneRoot->removeChild(m_ghostRoot);
                }
            }
            m_viewer->redraw();
        }
        m_ghostRoot.reset();
    }
}

void ShowFinalPreviewController::ensureToggleButton(Gui::View3DInventorViewer* viewer)
{
    destroyToggleButton();

    m_toggleButton = new QToolButton(viewer);
    m_toggleButton->setObjectName(QStringLiteral("ShowFinalToggle"));
    m_toggleButton->setText(tr("Show Final"));
    m_toggleButton->setCheckable(true);
    m_toggleButton->setChecked(false);
    m_toggleButton->setCursor(Qt::PointingHandCursor);
    m_toggleButton->setToolTip(
        tr("Overlay a translucent ghost of the Body's final Tip shape while editing this earlier feature")
    );
    connect(m_toggleButton, &QToolButton::toggled, this, &ShowFinalPreviewController::setGhostVisible);
    m_toggleButton->adjustSize();
    m_toggleButton->show();
    m_toggleButton->raise();
}

void ShowFinalPreviewController::destroyToggleButton()
{
    if (m_toggleButton) {
        m_toggleButton->hide();
        m_toggleButton->setObjectName(QString());
        m_toggleButton->setParent(nullptr);
        m_toggleButton->deleteLater();
        m_toggleButton = nullptr;
    }
}

void ShowFinalPreviewController::positionToggleButton()
{
    if (!m_toggleButton || !m_viewer) {
        return;
    }
    m_toggleButton->adjustSize();
    const int x = std::max(
        kRightMarginPx,
        m_viewer->width() - m_toggleButton->width() - kRightMarginPx
    );
    const int y = std::clamp(
        kTopOffsetBelowConfirmationPx,
        kRightMarginPx,
        std::max(kRightMarginPx, m_viewer->height() - m_toggleButton->height() - kRightMarginPx)
    );
    m_toggleButton->move(x, y);
    m_toggleButton->raise();
}

void ShowFinalPreviewController::clearSession()
{
    m_ghostVisible = false;
    detachGhost();
    destroyToggleButton();

    if (m_viewer) {
        m_viewer->removeEventFilter(this);
        m_viewer = nullptr;
    }
    m_snapshot.reset();
}

bool ShowFinalPreviewController::eventFilter(QObject* watched, QEvent* event)
{
    if (watched == m_viewer && event) {
        if (event->type() == QEvent::Resize || event->type() == QEvent::Show) {
            positionToggleButton();
        }
    }
    return QObject::eventFilter(watched, event);
}

}  // namespace PartDesignGui

#include "moc_ShowFinalPreviewController.cpp"
