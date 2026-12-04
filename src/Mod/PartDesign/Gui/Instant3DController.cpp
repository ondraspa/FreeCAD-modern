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
#include <cmath>

#include <QApplication>
#include <QDoubleSpinBox>
#include <QEvent>
#include <QFrame>
#include <QHBoxLayout>
#include <QKeyEvent>
#include <QLabel>
#include <QPushButton>
#include <QTimer>

#include <Inventor/SbViewVolume.h>
#include <Inventor/nodes/SoCamera.h>
#include <Inventor/nodes/SoGroup.h>
#include <Inventor/nodes/SoOrthographicCamera.h>
#include <Inventor/nodes/SoPerspectiveCamera.h>
#include <Inventor/nodes/SoPickStyle.h>
#include <Inventor/nodes/SoSeparator.h>

#include <App/Application.h>
#include <App/Document.h>
#include <App/DocumentObject.h>
#include <Base/Converter.h>
#include <Base/Parameter.h>
#include <Gui/Application.h>
#include <Gui/Control.h>
#include <Gui/Document.h>
#include <Gui/Inventor/Draggers/SoLinearDragger.h>
#include <Gui/Inventor/Draggers/SoLinearDraggerGeometry.h>
#include <Gui/Inventor/So3DAnnotation.h>
#include <Gui/MainWindow.h>
#include <Gui/Utilities.h>
#include <Gui/View3DInventor.h>
#include <Gui/View3DInventorViewer.h>
#include <Gui/ViewProviderDocumentObject.h>
#include <Mod/PartDesign/App/Body.h>
#include <Mod/PartDesign/App/Feature.h>

#include "Instant3DController.h"

namespace PartDesignGui
{

namespace
{

Instant3DController* g_instant3DController = nullptr;

constexpr int kCalloutOffsetXPx = 18;
constexpr int kCalloutOffsetYPx = -18;
constexpr int kViewportEdgePadPx = 10;

ParameterGrp::handle instant3DParamGroup()
{
    return App::GetApplication().GetParameterGroupByPath(
        "User parameter:BaseApp/Preferences/Mod/PartDesign"
    );
}

Gui::View3DInventorViewer* activeViewerForDocument(App::Document* appDoc)
{
    if (!Gui::Application::Instance) {
        return nullptr;
    }
    Gui::Document* guiDoc = appDoc ? Gui::Application::Instance->getDocument(appDoc)
                                   : Gui::Application::Instance->activeDocument();
    if (!guiDoc) {
        return nullptr;
    }
    auto* view = dynamic_cast<Gui::View3DInventor*>(guiDoc->getActiveView());
    if (!view && Gui::getMainWindow()) {
        view = dynamic_cast<Gui::View3DInventor*>(Gui::getMainWindow()->activeWindow());
    }
    return view ? view->getViewer() : nullptr;
}

double snapStepValue(double value, double step)
{
    if (step <= 1e-9) {
        return value;
    }
    return std::round(value / step) * step;
}

}  // namespace

void Instant3DController::init()
{
    if (!g_instant3DController && Gui::Application::Instance) {
        g_instant3DController = new Instant3DController();
        if (auto* app = QCoreApplication::instance()) {
            QObject::connect(app, &QCoreApplication::aboutToQuit, []() {
                Instant3DController::shutdown();
            });
        }
    }
}

void Instant3DController::shutdown()
{
    if (g_instant3DController) {
        g_instant3DController->clearHandle();
        delete g_instant3DController;
        g_instant3DController = nullptr;
    }
}

Instant3DController* Instant3DController::instance()
{
    return g_instant3DController;
}

bool Instant3DController::isEnabled()
{
    return instant3DParamGroup()->GetBool("Instant3D", true);
}

void Instant3DController::setEnabled(bool enabled)
{
    instant3DParamGroup()->SetBool("Instant3D", enabled);
    if (g_instant3DController) {
        if (enabled) {
            g_instant3DController->refreshFromSelection();
        }
        else {
            g_instant3DController->clearHandle();
        }
    }
}

Instant3DController::Instant3DController(QObject* parent)
    : QObject(parent)
    , Gui::SelectionObserver(true)
{
    m_cameraHeightSensor.setFunction(&Instant3DController::cameraSensorCB);
    m_cameraHeightSensor.setData(this);
    m_cameraPositionSensor.setFunction(&Instant3DController::cameraSensorCB);
    m_cameraPositionSensor.setData(this);
    m_cameraOrientationSensor.setFunction(&Instant3DController::cameraSensorCB);
    m_cameraOrientationSensor.setData(this);

    if (Gui::Application::Instance) {
        m_connInEdit = Gui::Application::Instance->signalInEdit.connect(
            [this](const Gui::ViewProviderDocumentObject&) { clearHandle(); }
        );
        m_connResetEdit = Gui::Application::Instance->signalResetEdit.connect(
            [this](const Gui::ViewProviderDocumentObject&) {
                QTimer::singleShot(0, this, &Instant3DController::refreshFromSelection);
            }
        );
        m_connDeleteDoc = Gui::Application::Instance->signalDeleteDocument.connect(
            [this](const Gui::Document& doc) {
                if (m_target && m_target->feature
                    && m_target->feature->getDocument() == doc.getDocument()) {
                    clearHandle();
                }
            }
        );
    }

    m_connDeletedObj = App::GetApplication().signalDeletedObject.connect(
        [this](const App::DocumentObject& obj) {
            if (m_target && (m_target->feature == &obj || m_target->body == &obj)) {
                clearHandle();
            }
        }
    );

    m_connChangedObj = App::GetApplication().signalChangedObject.connect(
        [this](const App::DocumentObject& obj, const App::Property&) {
            if (m_target && !m_dragging && !m_inlineEditing && m_target->feature == &obj) {
                syncHandleFromFeature();
            }
        }
    );
}

Instant3DController::~Instant3DController()
{
    clearHandle();
}

bool Instant3DController::hasActiveHandle() const
{
    return m_target.has_value() && m_overlayRoot != nullptr && !m_viewer.isNull();
}

const std::optional<Instant3DTarget>& Instant3DController::activeTarget() const
{
    return m_target;
}

QWidget* Instant3DController::calloutWidget() const
{
    return m_callout;
}

void Instant3DController::onSelectionChanged(const Gui::SelectionChanges& msg)
{
    if (m_dragging) {
        return;
    }

    switch (msg.Type) {
        case Gui::SelectionChanges::AddSelection:
        case Gui::SelectionChanges::RmvSelection:
        case Gui::SelectionChanges::SetSelection:
        case Gui::SelectionChanges::ClrSelection:
            refreshFromSelection();
            break;
        default:
            break;
    }
}

void Instant3DController::refreshFromSelection()
{
    if (m_dragging) {
        return;
    }

    if (!isEnabled() || !Gui::Application::Instance || Gui::Control().activeDialog() != nullptr) {
        clearHandle();
        return;
    }

    if (auto* activeGuiDoc = Gui::Application::Instance->activeDocument()) {
        if (activeGuiDoc->getInEdit() != nullptr) {
            clearHandle();
            return;
        }
    }

    auto selection = Gui::Selection().getSelectionEx(
        nullptr,
        App::DocumentObject::getClassTypeId(),
        Gui::ResolveMode::OldStyleElement
    );
    if (selection.size() != 1) {
        clearHandle();
        return;
    }

    App::DocumentObject* selObj = selection.front().getObject();
    if (!selObj || !selObj->getDocument()) {
        clearHandle();
        return;
    }

    auto target = Instant3DHelper::resolveTarget(selObj);
    if (!target || target->hasExpression) {
        clearHandle();
        return;
    }

    Gui::View3DInventorViewer* viewer = activeViewerForDocument(selObj->getDocument());
    if (!viewer) {
        clearHandle();
        return;
    }

    attachToTarget(*target, viewer);
}

void Instant3DController::attachToTarget(
    const Instant3DTarget& target,
    Gui::View3DInventorViewer* viewer
)
{
    if (!viewer) {
        clearHandle();
        return;
    }

    clearHandle();

    auto* sceneRoot = dynamic_cast<SoGroup*>(viewer->getSceneGraph());
    if (!sceneRoot) {
        return;
    }

    m_target = target;
    m_viewer = viewer;
    m_viewer->installEventFilter(this);

    m_overlayRoot = new SoSeparator;
    m_overlayRoot->setName("Instant3D_OverlayRoot");
    m_overlayRoot->renderCaching = SoSeparator::OFF;

    auto* annotation = new Gui::So3DAnnotation;
    m_overlayRoot->addChild(annotation);

    auto* pickStyle = new SoPickStyle;
    pickStyle->style = SoPickStyle::SHAPE_ON_TOP;
    annotation->addChild(pickStyle);

    m_draggerContainer = new Gui::SoLinearDraggerContainer;
    m_draggerContainer->visible = true;
    m_draggerContainer->translation.setValue(Base::convertTo<SbVec3f>(target.origin));
    m_draggerContainer->setPointerDirection(Base::convertTo<SbVec3f>(target.direction));
    annotation->addChild(m_draggerContainer);

    m_dragger = m_draggerContainer->getDragger();
    m_dragger->labelVisible = false;
    m_dragger->instantiateBaseGeometry();
    if (auto* arrow = SO_GET_PART(m_dragger, "arrow", Gui::SoArrowGeometry)) {
        arrow->cylinderHeight = 3.5F;
        arrow->cylinderRadius = 0.22F;
    }
    m_dragger->color.setValue(0.18F, 0.56F, 0.98F);
    m_dragger->activeColor.setValue(1.0F, 0.62F, 0.08F);
    if (auto* baseGeom = SO_GET_PART(m_dragger, "baseGeom", Gui::SoArrowBase)) {
        baseGeom->color.setValue(0.32F, 0.68F, 0.98F);
    }

    const float initialTravel = static_cast<float>(target.value * target.multFactor);
    m_dragger->translation.setValue(0.0F, initialTravel, 0.0F);
    m_dragger->translationIncrement.setValue(0.1);
    m_dragger->translationIncrementCount.setValue(0);

    m_dragger->addStartCallback(&Instant3DController::dragStartCB, this);
    m_dragger->addMotionCallback(&Instant3DController::dragMotionCB, this);
    m_dragger->addFinishCallback(&Instant3DController::dragFinishCB, this);

    sceneRoot->addChild(m_overlayRoot);
    attachCameraSensors();

    ensureCalloutWidget(viewer);
    updateCalloutText(target.value);
    updateDraggerScaleAndCallout();
    viewer->redraw();
}

void Instant3DController::clearHandle()
{
    if (m_transactionOpen && m_target && m_target->feature && m_target->feature->getDocument()) {
        m_target->feature->getDocument()->abortTransaction();
    }
    m_transactionOpen = false;
    m_dragging = false;
    m_dragChanged = false;
    m_inlineEditing = false;

    detachCameraSensors();
    detachSceneGraph();
    destroyCalloutWidget();

    if (m_viewer) {
        m_viewer->removeEventFilter(this);
        m_viewer->redraw();
    }
    m_viewer = nullptr;
    m_target.reset();
}

void Instant3DController::detachSceneGraph()
{
    if (m_dragger) {
        m_dragger->removeStartCallback(&Instant3DController::dragStartCB, this);
        m_dragger->removeMotionCallback(&Instant3DController::dragMotionCB, this);
        m_dragger->removeFinishCallback(&Instant3DController::dragFinishCB, this);
        m_dragger = nullptr;
    }
    m_draggerContainer = nullptr;

    if (m_overlayRoot) {
        if (m_viewer) {
            if (auto* sceneRoot = dynamic_cast<SoGroup*>(m_viewer->getSceneGraph())) {
                if (sceneRoot->findChild(m_overlayRoot) >= 0) {
                    sceneRoot->removeChild(m_overlayRoot);
                }
            }
        }
        m_overlayRoot.reset();
    }
}

void Instant3DController::attachCameraSensors()
{
    detachCameraSensors();
    if (!m_viewer || !m_viewer->getSoRenderManager()) {
        return;
    }
    SoCamera* cam = m_viewer->getSoRenderManager()->getCamera();
    if (!cam) {
        return;
    }
    if (auto* ortho = dynamic_cast<SoOrthographicCamera*>(cam)) {
        m_cameraHeightSensor.attach(&ortho->height);
    }
    m_cameraPositionSensor.attach(&cam->position);
    m_cameraOrientationSensor.attach(&cam->orientation);
}

void Instant3DController::detachCameraSensors()
{
    m_cameraHeightSensor.detach();
    m_cameraPositionSensor.detach();
    m_cameraOrientationSensor.detach();
}

void Instant3DController::cameraSensorCB(void* data, SoSensor*)
{
    if (auto* self = static_cast<Instant3DController*>(data)) {
        self->updateDraggerScaleAndCallout();
    }
}

void Instant3DController::updateDraggerScaleAndCallout()
{
    if (!m_target || !m_viewer || !m_viewer->getSoRenderManager()) {
        return;
    }
    SoCamera* cam = m_viewer->getSoRenderManager()->getCamera();
    if (!cam) {
        return;
    }

    const Base::Vector3d tip = m_target->handleTipPosition();
    const SbVec3f tipSb = Base::convertTo<SbVec3f>(tip);

    if (m_dragger) {
        const SbViewportRegion& vp = m_viewer->getSoRenderManager()->getViewportRegion();
        const SbViewVolume vv = cam->getViewVolume(vp.getViewportAspectRatio());
        const float scale = std::max(0.05F, vv.getWorldToScreenScale(tipSb, 0.015F));
        m_dragger->geometryScale.setValue(scale, scale, scale);
        const double inc = std::max(
            0.05,
            m_target->multFactor * std::pow(10.0, std::floor(std::log10(static_cast<double>(scale))))
                * 0.1
        );
        m_dragger->translationIncrement.setValue(inc);
    }

    if (m_callout && m_callout->isVisible()) {
        const SbVec2s vpPt = m_viewer->getPointOnViewport(tipSb);
        const QPoint screenPt = m_viewer->toQPoint(vpPt);
        m_callout->adjustSize();

        const int maxX = std::max(kViewportEdgePadPx, m_viewer->width() - m_callout->width() - kViewportEdgePadPx);
        const int maxY = std::max(kViewportEdgePadPx, m_viewer->height() - m_callout->height() - kViewportEdgePadPx);
        const int x = std::clamp(screenPt.x() + kCalloutOffsetXPx, kViewportEdgePadPx, maxX);
        const int y = std::clamp(screenPt.y() + kCalloutOffsetYPx, kViewportEdgePadPx, maxY);
        m_callout->move(x, y);
        m_callout->raise();
    }
}

void Instant3DController::syncHandleFromFeature()
{
    if (!m_target) {
        return;
    }
    auto val = Instant3DHelper::readCurrentValue(*m_target);
    if (!val) {
        return;
    }
    m_target->value = *val;
    if (m_dragger) {
        m_dragger->translation.setValue(0.0F, static_cast<float>(*val * m_target->multFactor), 0.0F);
    }
    updateCalloutText(*val);
    updateDraggerScaleAndCallout();
}

void Instant3DController::ensureCalloutWidget(Gui::View3DInventorViewer* viewer)
{
    destroyCalloutWidget();

    m_callout = new QFrame(viewer);
    m_callout->setObjectName(QStringLiteral("Instant3DCallout"));
    m_callout->setFrameShape(QFrame::StyledPanel);
    m_callout->setAttribute(Qt::WA_StyledBackground, true);

    auto* layout = new QHBoxLayout(m_callout);
    layout->setContentsMargins(8, 4, 8, 4);
    layout->setSpacing(6);

    m_titleLabel = new QLabel(
        m_target ? QString::fromStdString(m_target->label) : QString(),
        m_callout
    );
    m_titleLabel->setObjectName(QStringLiteral("instant3DCalloutTitle"));
    layout->addWidget(m_titleLabel);

    m_valueButton = new QPushButton(m_callout);
    m_valueButton->setObjectName(QStringLiteral("instant3DCalloutValue"));
    m_valueButton->setFlat(true);
    m_valueButton->setCursor(Qt::PointingHandCursor);
    m_valueButton->setToolTip(tr("Click to enter an exact dimension value (Instant3D)"));
    connect(m_valueButton, &QPushButton::clicked, this, &Instant3DController::beginInlineEdit);
    layout->addWidget(m_valueButton);

    m_valueSpinBox = new QDoubleSpinBox(m_callout);
    m_valueSpinBox->setObjectName(QStringLiteral("instant3DCalloutSpinBox"));
    m_valueSpinBox->setDecimals(2);
    m_valueSpinBox->setRange(
        m_target ? m_target->minValue : 0.01,
        m_target ? m_target->maxValue : 1e6
    );
    m_valueSpinBox->setSingleStep(1.0);
    m_valueSpinBox->setSuffix(QStringLiteral(" mm"));
    m_valueSpinBox->setKeyboardTracking(false);
    m_valueSpinBox->hide();
    m_valueSpinBox->installEventFilter(this);
    connect(m_valueSpinBox, &QDoubleSpinBox::editingFinished, this, [this]() {
        if (m_inlineEditing) {
            commitInlineEdit();
        }
    });
    layout->addWidget(m_valueSpinBox);

    m_callout->adjustSize();
    m_callout->show();
    m_callout->raise();
}

void Instant3DController::destroyCalloutWidget()
{
    if (m_valueSpinBox) {
        m_valueSpinBox->removeEventFilter(this);
    }
    if (m_callout) {
        m_callout->hide();
        m_callout->setObjectName(QString());
        m_callout->setParent(nullptr);
        m_callout->deleteLater();
        m_callout = nullptr;
    }
    m_titleLabel = nullptr;
    m_valueButton = nullptr;
    m_valueSpinBox = nullptr;
}

void Instant3DController::updateCalloutText(double value)
{
    if (m_valueButton) {
        m_valueButton->setText(QStringLiteral("%1 mm").arg(value, 0, 'f', 2));
    }
    if (m_callout) {
        m_callout->adjustSize();
    }
}

void Instant3DController::beginInlineEdit()
{
    if (!m_target || !m_valueButton || !m_valueSpinBox) {
        return;
    }
    m_inlineEditing = true;
    m_valueSpinBox->setValue(m_target->value);
    m_valueButton->hide();
    m_valueSpinBox->show();
    m_valueSpinBox->setFocus();
    m_valueSpinBox->selectAll();
    updateDraggerScaleAndCallout();
}

void Instant3DController::commitInlineEdit()
{
    if (!m_inlineEditing || !m_valueSpinBox) {
        return;
    }
    const double entered = m_valueSpinBox->value();
    m_inlineEditing = false;
    m_valueSpinBox->hide();
    if (m_valueButton) {
        m_valueButton->show();
    }
    applyExactValue(entered);
}

void Instant3DController::cancelInlineEdit()
{
    if (!m_inlineEditing) {
        return;
    }
    m_inlineEditing = false;
    if (m_valueSpinBox) {
        m_valueSpinBox->hide();
    }
    if (m_valueButton) {
        m_valueButton->show();
    }
    updateDraggerScaleAndCallout();
}

bool Instant3DController::applyExactValue(double newValue)
{
    if (!m_target || !m_target->feature || !m_target->feature->getDocument()) {
        return false;
    }
    const double clamped = std::clamp(newValue, m_target->minValue, m_target->maxValue);
    if (std::abs(clamped - m_target->value) <= 1e-6) {
        updateCalloutText(m_target->value);
        updateDraggerScaleAndCallout();
        return true;
    }

    App::Document* doc = m_target->feature->getDocument();
    const std::string txName = "Instant3D: " + m_target->label;
    doc->openTransaction(txName.c_str());
    const bool ok = Instant3DHelper::applyValue(*m_target, clamped, /*recomputeDoc=*/true);
    if (ok) {
        doc->commitTransaction();
        m_target->value = clamped;
        if (m_dragger) {
            m_dragger->translation.setValue(
                0.0F,
                static_cast<float>(clamped * m_target->multFactor),
                0.0F
            );
        }
        updateCalloutText(clamped);
        updateDraggerScaleAndCallout();
        if (m_viewer) {
            m_viewer->redraw();
        }
    }
    else {
        doc->abortTransaction();
    }
    return ok;
}

bool Instant3DController::eventFilter(QObject* watched, QEvent* event)
{
    if (watched == m_viewer && event) {
        if (event->type() == QEvent::Resize || event->type() == QEvent::Show) {
            updateDraggerScaleAndCallout();
        }
        else if (event->type() == QEvent::Hide) {
            if (m_callout) {
                m_callout->hide();
            }
        }
    }
    else if (watched == m_valueSpinBox && event && event->type() == QEvent::KeyPress) {
        auto* keyEv = static_cast<QKeyEvent*>(event);
        if (keyEv->key() == Qt::Key_Escape) {
            cancelInlineEdit();
            return true;
        }
        if (keyEv->key() == Qt::Key_Return || keyEv->key() == Qt::Key_Enter) {
            commitInlineEdit();
            return true;
        }
    }
    return QObject::eventFilter(watched, event);
}

void Instant3DController::dragStartCB(void* data, SoDragger*)
{
    if (auto* self = static_cast<Instant3DController*>(data)) {
        self->onDragStart();
    }
}

void Instant3DController::dragMotionCB(void* data, SoDragger*)
{
    if (auto* self = static_cast<Instant3DController*>(data)) {
        self->onDragMotion();
    }
}

void Instant3DController::dragFinishCB(void* data, SoDragger*)
{
    if (auto* self = static_cast<Instant3DController*>(data)) {
        self->onDragFinish();
    }
}

void Instant3DController::onDragStart()
{
    if (!m_target || !m_target->feature || !m_dragger) {
        return;
    }
    cancelInlineEdit();
    m_dragging = true;
    m_dragChanged = false;
    m_dragInitialValue = m_target->value;
    m_dragger->translationIncrementCount.setValue(0);

    if (App::Document* doc = m_target->feature->getDocument()) {
        const std::string txName = "Instant3D: " + m_target->label;
        doc->openTransaction(txName.c_str());
        m_transactionOpen = true;
    }
}

void Instant3DController::onDragMotion()
{
    if (!m_dragging || !m_target || !m_dragger) {
        return;
    }

    const double rawDelta = m_dragger->translationIncrementCount.getValue()
        * m_dragger->translationIncrement.getValue();
    const double paramDelta = (std::abs(m_target->multFactor) > 1e-6)
        ? (rawDelta / m_target->multFactor)
        : rawDelta;

    const bool fineSnap = (QApplication::queryKeyboardModifiers() & Qt::ShiftModifier) != 0;
    const double step = fineSnap ? 0.1 : 1.0;
    const double candidate = std::clamp(
        snapStepValue(m_dragInitialValue + paramDelta, step),
        m_target->minValue,
        m_target->maxValue
    );

    if (std::abs(candidate - m_target->value) <= 1e-6) {
        return;
    }

    m_dragChanged = true;
    m_target->value = candidate;
    Instant3DHelper::applyValue(*m_target, candidate, /*recomputeDoc=*/true);
    m_dragger->translation.setValue(
        0.0F,
        static_cast<float>(candidate * m_target->multFactor),
        0.0F
    );
    updateCalloutText(candidate);
    updateDraggerScaleAndCallout();
}

void Instant3DController::onDragFinish()
{
    if (!m_dragging) {
        return;
    }
    m_dragging = false;

    if (m_transactionOpen && m_target && m_target->feature && m_target->feature->getDocument()) {
        App::Document* doc = m_target->feature->getDocument();
        if (m_dragChanged) {
            doc->commitTransaction();
        }
        else {
            doc->abortTransaction();
        }
    }
    m_transactionOpen = false;

    if (!m_dragChanged) {
        // Single-click on the Instant3D arrow without dragging opens inline numeric entry!
        beginInlineEdit();
    }
    else {
        syncHandleFromFeature();
    }
}

}  // namespace PartDesignGui

#include "moc_Instant3DController.cpp"
