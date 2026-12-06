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
#include <cstdint>
#include <iomanip>
#include <sstream>
#include <string>
#include <unordered_map>

#include <QDoubleSpinBox>
#include <QHBoxLayout>
#include <QLabel>
#include <QMouseEvent>
#include <QSlider>
#include <QToolButton>
#include <QVBoxLayout>

#include <Inventor/SbPlane.h>
#include <Inventor/SbRotation.h>
#include <Inventor/SoPrimitiveVertex.h>
#include <Inventor/actions/SoCallbackAction.h>
#include <Inventor/actions/SoGetBoundingBoxAction.h>
#include <Inventor/nodes/SoClipPlane.h>
#include <Inventor/nodes/SoCoordinate3.h>
#include <Inventor/nodes/SoDrawStyle.h>
#include <Inventor/nodes/SoGroup.h>
#include <Inventor/nodes/SoIndexedFaceSet.h>
#include <Inventor/nodes/SoLightModel.h>
#include <Inventor/nodes/SoLineSet.h>
#include <Inventor/nodes/SoMaterial.h>
#include <Inventor/nodes/SoSeparator.h>
#include <Inventor/nodes/SoShape.h>
#include <Inventor/nodes/SoShapeHints.h>
#include <Inventor/nodes/SoSwitch.h>

#include <App/Application.h>
#include <App/Document.h>
#include <App/DocumentObject.h>
#include <Base/Interpreter.h>
#include <Gui/Application.h>
#include <Gui/Command.h>
#include <Gui/Inventor/Draggers/SoLinearDragger.h>
#include <Gui/View3DInventor.h>
#include <Gui/View3DInventorViewer.h>
#include <Gui/ViewProvider.h>

#include "LiveSectionOverlay.h"

namespace Gui
{

namespace
{

constexpr int kSliderSteps = 1000;
constexpr double kPi = 3.14159265358979323846;

const SbColor kCapPalette[] = {
    SbColor(0.68f, 0.80f, 0.92f),  // soft engineering steel blue
    SbColor(0.92f, 0.78f, 0.66f),  // warm copper/amber
    SbColor(0.72f, 0.86f, 0.74f),  // sage green
    SbColor(0.84f, 0.76f, 0.90f),  // soft lavender
    SbColor(0.90f, 0.86f, 0.68f),  // brass sand
    SbColor(0.70f, 0.85f, 0.86f),  // muted teal
};

const float kHatchAngles[] = {45.0f, -45.0f, 30.0f, -60.0f, 60.0f, -30.0f};

struct MeshCollectContext
{
    SoSeparator* skipNode {nullptr};
    SoSwitch* skipGizmo {nullptr};
    std::unordered_map<const SoNode*, std::size_t> shapeToGroup;
    std::vector<SectionMeshGroup> groups;
};

void collectTriangleCB(
    void* userdata,
    SoCallbackAction* action,
    const SoPrimitiveVertex* v1,
    const SoPrimitiveVertex* v2,
    const SoPrimitiveVertex* v3
)
{
    auto* ctx = static_cast<MeshCollectContext*>(userdata);
    if (!ctx || !action || !v1 || !v2 || !v3) {
        return;
    }

    const SoPath* path = action->getCurPath();
    if (!path) {
        return;
    }
    if ((ctx->skipNode && path->containsNode(ctx->skipNode))
        || (ctx->skipGizmo && path->containsNode(ctx->skipGizmo))) {
        return;
    }

    // Group triangles by parent shape node so distinct bodies/parts receive distinct cap colors
    const SoNode* tail = path->getTail();
    const SoNode* groupKey = tail;
    if (path->getLength() >= 2) {
        groupKey = path->getNodeFromTail(1);
    }

    auto it = ctx->shapeToGroup.find(groupKey);
    std::size_t groupIdx = 0;
    if (it == ctx->shapeToGroup.end()) {
        groupIdx = ctx->groups.size();
        ctx->shapeToGroup.emplace(groupKey, groupIdx);
        SectionMeshGroup grp;
        grp.id = "body_" + std::to_string(groupIdx);
        grp.capColor = kCapPalette[groupIdx % std::size(kCapPalette)];
        grp.hatchAngleDeg = kHatchAngles[groupIdx % std::size(kHatchAngles)];
        ctx->groups.push_back(std::move(grp));
    }
    else {
        groupIdx = it->second;
    }

    const SbMatrix& mm = action->getModelMatrix();
    SbVec3f p1;
    SbVec3f p2;
    SbVec3f p3;
    mm.multVecMatrix(v1->getPoint(), p1);
    mm.multVecMatrix(v2->getPoint(), p2);
    mm.multVecMatrix(v3->getPoint(), p3);

    // Filter out degenerate slivers
    if ((p2 - p1).cross(p3 - p1).sqrLength() <= 1e-12f) {
        return;
    }
    ctx->groups[groupIdx].triangles.push_back(SectionTriangle {p1, p2, p3});
}

QToolButton* makeTogglePill(const QString& text, const QString& tip, QWidget* parent)
{
    auto* btn = new QToolButton(parent);
    btn->setCheckable(true);
    btn->setAutoRaise(false);
    btn->setFocusPolicy(Qt::NoFocus);
    btn->setText(text);
    btn->setToolTip(tip);
    return btn;
}

}  // namespace

LiveSectionOverlay::LiveSectionOverlay(QWidget* parent)
    : QFrame(parent)
    , SelectionObserver(false)
{
    setObjectName(QStringLiteral("LiveSectionOverlay"));
    setFrameShape(QFrame::StyledPanel);
    setAttribute(Qt::WA_StyledBackground, true);
    setupUi();

    m_connRecomputed = App::GetApplication().signalRelabelDocument.connect([this](const App::Document&) {
        if (m_active) {
            refreshMeshCache();
        }
    });

    hide();
}

LiveSectionOverlay::~LiveSectionOverlay()
{
    deactivate();
}

void LiveSectionOverlay::setupUi()
{
    // Light translucent frost styling matching Phase 5 floating dimension editors
    setStyleSheet(QStringLiteral(
        "QFrame#LiveSectionOverlay {"
        "  background-color: rgba(248, 250, 253, 232);"
        "  border: 1px solid rgba(15, 23, 42, 42);"
        "  border-radius: 10px;"
        "  color: #1e293b;"
        "}"
        "QFrame#LiveSectionOverlay QLabel {"
        "  color: #334155;"
        "  font-size: 11px;"
        "  font-weight: 600;"
        "  background: transparent;"
        "}"
        "QFrame#LiveSectionOverlay QToolButton {"
        "  background-color: rgba(255, 255, 255, 190);"
        "  border: 1px solid rgba(15, 23, 42, 32);"
        "  border-radius: 5px;"
        "  color: #1e293b;"
        "  padding: 2px 7px;"
        "  font-size: 11px;"
        "  font-weight: 600;"
        "  min-height: 20px;"
        "}"
        "QFrame#LiveSectionOverlay QToolButton:hover {"
        "  background-color: rgba(226, 232, 240, 225);"
        "}"
        "QFrame#LiveSectionOverlay QToolButton:checked {"
        "  background-color: rgba(37, 99, 235, 220);"
        "  border-color: rgba(29, 78, 216, 240);"
        "  color: #ffffff;"
        "}"
        "QFrame#LiveSectionOverlay QToolButton#liveSectionCloseBtn {"
        "  background: transparent;"
        "  border: none;"
        "  color: #64748b;"
        "  padding: 2px 5px;"
        "  font-size: 12px;"
        "}"
        "QFrame#LiveSectionOverlay QToolButton#liveSectionCloseBtn:hover {"
        "  background-color: rgba(239, 68, 68, 35);"
        "  color: #dc2626;"
        "}"
        "QFrame#LiveSectionOverlay QDoubleSpinBox {"
        "  background-color: rgba(255, 255, 255, 225);"
        "  border: 1px solid rgba(15, 23, 42, 38);"
        "  border-radius: 5px;"
        "  color: #0f172a;"
        "  padding: 1px 4px;"
        "  font-size: 11px;"
        "  min-height: 20px;"
        "}"
        "QFrame#LiveSectionOverlay QSlider::groove:horizontal {"
        "  height: 4px;"
        "  background: rgba(148, 163, 184, 120);"
        "  border-radius: 2px;"
        "}"
        "QFrame#LiveSectionOverlay QSlider::handle:horizontal {"
        "  width: 12px;"
        "  height: 12px;"
        "  margin: -4px 0;"
        "  border-radius: 6px;"
        "  background: #2563eb;"
        "}"
    ));

    auto* root = new QVBoxLayout(this);
    root->setContentsMargins(8, 6, 8, 6);
    root->setSpacing(5);

    // Row 1: Plane presets, Pick Face, Flip, Visual toggles, Freeze, Close
    auto* topRow = new QHBoxLayout();
    topRow->setSpacing(4);

    auto* titleLbl = new QLabel(tr("Section"), this);
    titleLbl->setCursor(Qt::SizeAllCursor);
    topRow->addWidget(titleLbl);

    m_btnXY = makeTogglePill(tr("XY"), tr("Cut parallel to XY plane (Z normal)"), this);
    m_btnXZ = makeTogglePill(tr("XZ"), tr("Cut parallel to XZ plane (Y normal)"), this);
    m_btnYZ = makeTogglePill(tr("YZ"), tr("Cut parallel to YZ plane (X normal)"), this);
    m_btnPickFace = makeTogglePill(tr("Face"), tr("Click any planar 3D face to align section plane"), this);
    m_btnFlip = makeTogglePill(QStringLiteral("⇄"), tr("Flip section side"), this);
    m_btnFlip->setCheckable(false);

    topRow->addWidget(m_btnXY);
    topRow->addWidget(m_btnXZ);
    topRow->addWidget(m_btnYZ);
    topRow->addWidget(m_btnPickFace);
    topRow->addWidget(m_btnFlip);

    topRow->addSpacing(4);

    m_btnCap = makeTogglePill(tr("Cap"), tr("Toggle solid filled cut caps"), this);
    m_btnCap->setChecked(true);
    m_btnHatch = makeTogglePill(tr("Hatch"), tr("Toggle diagonal section hatching"), this);
    m_btnHatch->setChecked(true);
    m_btnGizmo = makeTogglePill(tr("Gizmo"), tr("Toggle interactive 3D drag arrow"), this);
    m_btnGizmo->setChecked(true);

    m_btnFreeze = new QToolButton(this);
    m_btnFreeze->setFocusPolicy(Qt::NoFocus);
    m_btnFreeze->setText(tr("Freeze"));
    m_btnFreeze->setToolTip(tr("Create a permanent exact cross-section wire/slice object in the document"));

    m_btnClose = new QToolButton(this);
    m_btnClose->setObjectName(QStringLiteral("liveSectionCloseBtn"));
    m_btnClose->setFocusPolicy(Qt::NoFocus);
    m_btnClose->setText(QStringLiteral("✕"));
    m_btnClose->setToolTip(tr("Close Section View"));

    topRow->addWidget(m_btnCap);
    topRow->addWidget(m_btnHatch);
    topRow->addWidget(m_btnGizmo);
    topRow->addWidget(m_btnFreeze);
    topRow->addWidget(m_btnClose);
    root->addLayout(topRow);

    // Row 2: Offset slider + typed offset + Tilt U/V
    auto* bottomRow = new QHBoxLayout();
    bottomRow->setSpacing(5);

    bottomRow->addWidget(new QLabel(tr("Offset"), this));
    m_offsetSlider = new QSlider(Qt::Horizontal, this);
    m_offsetSlider->setRange(0, kSliderSteps);
    m_offsetSlider->setValue(kSliderSteps / 2);
    m_offsetSlider->setMinimumWidth(120);
    m_offsetSlider->setFocusPolicy(Qt::NoFocus);
    bottomRow->addWidget(m_offsetSlider, 1);

    m_offsetSpin = new QDoubleSpinBox(this);
    m_offsetSpin->setDecimals(2);
    m_offsetSpin->setRange(-1e6, 1e6);
    m_offsetSpin->setSingleStep(1.0);
    m_offsetSpin->setSuffix(QStringLiteral(" mm"));
    m_offsetSpin->setMaximumWidth(86);
    bottomRow->addWidget(m_offsetSpin);

    bottomRow->addWidget(new QLabel(tr("Tilt"), this));
    m_tiltUSpin = new QDoubleSpinBox(this);
    m_tiltUSpin->setDecimals(1);
    m_tiltUSpin->setRange(-89.0, 89.0);
    m_tiltUSpin->setSingleStep(5.0);
    m_tiltUSpin->setSuffix(QStringLiteral("°"));
    m_tiltUSpin->setToolTip(tr("Tilt plane around local U axis"));
    m_tiltUSpin->setMaximumWidth(64);
    bottomRow->addWidget(m_tiltUSpin);

    m_tiltVSpin = new QDoubleSpinBox(this);
    m_tiltVSpin->setDecimals(1);
    m_tiltVSpin->setRange(-89.0, 89.0);
    m_tiltVSpin->setSingleStep(5.0);
    m_tiltVSpin->setSuffix(QStringLiteral("°"));
    m_tiltVSpin->setToolTip(tr("Tilt plane around local V axis"));
    m_tiltVSpin->setMaximumWidth(64);
    bottomRow->addWidget(m_tiltVSpin);

    m_statusLabel = new QLabel(this);
    m_statusLabel->hide();
    bottomRow->addWidget(m_statusLabel);

    root->addLayout(bottomRow);

    connect(m_btnXY, &QToolButton::clicked, this, [this]() { setPlanePreset(PlanePreset::XY); });
    connect(m_btnXZ, &QToolButton::clicked, this, [this]() { setPlanePreset(PlanePreset::XZ); });
    connect(m_btnYZ, &QToolButton::clicked, this, [this]() { setPlanePreset(PlanePreset::YZ); });
    connect(m_btnPickFace, &QToolButton::toggled, this, &LiveSectionOverlay::setPickFaceMode);
    connect(m_btnFlip, &QToolButton::clicked, this, &LiveSectionOverlay::flipNormal);
    connect(m_btnCap, &QToolButton::toggled, this, &LiveSectionOverlay::setShowCap);
    connect(m_btnHatch, &QToolButton::toggled, this, &LiveSectionOverlay::setShowHatch);
    connect(m_btnGizmo, &QToolButton::toggled, this, &LiveSectionOverlay::setShowGizmo);
    connect(m_btnFreeze, &QToolButton::clicked, this, &LiveSectionOverlay::freezeSectionToDocument);
    connect(m_btnClose, &QToolButton::clicked, this, &LiveSectionOverlay::deactivate);

    connect(m_offsetSlider, &QSlider::valueChanged, this, [this](int sliderVal) {
        if (m_updatingControls) {
            return;
        }
        const double t = static_cast<double>(sliderVal) / static_cast<double>(kSliderSteps);
        const double val = m_offsetMin + t * (m_offsetMax - m_offsetMin);
        setOffset(val);
    });
    connect(
        m_offsetSpin,
        qOverload<double>(&QDoubleSpinBox::valueChanged),
        this,
        [this](double val) {
            if (!m_updatingControls) {
                setOffset(val);
            }
        }
    );
    connect(
        m_tiltUSpin,
        qOverload<double>(&QDoubleSpinBox::valueChanged),
        this,
        [this](double val) {
            if (!m_updatingControls) {
                setTiltAngles(val, m_tiltVDeg);
            }
        }
    );
    connect(
        m_tiltVSpin,
        qOverload<double>(&QDoubleSpinBox::valueChanged),
        this,
        [this](double val) {
            if (!m_updatingControls) {
                setTiltAngles(m_tiltUDeg, val);
            }
        }
    );
}

bool LiveSectionOverlay::isActive() const
{
    return m_active;
}

void LiveSectionOverlay::activate(View3DInventor* view)
{
    if (!view || !view->getViewer()) {
        return;
    }
    if (m_active && m_view == view) {
        show();
        raise();
        return;
    }
    if (m_active) {
        deactivate();
    }

    m_view = view;
    m_active = true;
    m_userDraggedPill = false;
    m_flipped = false;
    m_tiltUDeg = 0.0;
    m_tiltVDeg = 0.0;

    attachSceneNodes();
    collectSceneMeshes();

    // Default to XZ (or XY) centered through the model bounding box
    setPlanePreset(PlanePreset::XZ);
    syncTiltControlsFromValue();

    adjustSize();
    show();
    raise();
    Q_EMIT activeStateChanged(true);
}

void LiveSectionOverlay::deactivate()
{
    if (m_pickFaceMode) {
        setPickFaceMode(false);
    }
    detachSceneNodes();
    m_meshGroups.clear();
    m_view = nullptr;

    const bool wasActive = m_active;
    m_active = false;
    hide();
    if (wasActive) {
        Q_EMIT activeStateChanged(false);
    }
}

void LiveSectionOverlay::toggle(View3DInventor* view)
{
    if (m_active) {
        deactivate();
    }
    else {
        activate(view);
    }
}

void LiveSectionOverlay::attachSceneNodes()
{
    detachSceneNodes();
    if (!m_view || !m_view->getViewer()) {
        return;
    }

    View3DInventorViewer* viewer = m_view->getViewer();
    auto* root = dynamic_cast<SoGroup*>(viewer->getSceneGraph());
    if (!root) {
        return;
    }

    m_sceneRoot = root;
    m_sceneRoot->ref();

    m_clipPlane = new SoClipPlane();
    m_clipPlane->ref();
    m_clipPlane->on.setValue(true);

    m_overlayRoot = new SoSeparator();
    m_overlayRoot->ref();
    m_capGroup = new SoSeparator();
    m_frameGroup = new SoSeparator();
    m_gizmoSwitch = new SoSwitch();
    m_gizmoSwitch->whichChild.setValue(m_showGizmo ? SO_SWITCH_ALL : SO_SWITCH_NONE);

    m_dragContainer = new SoLinearDraggerContainer();
    m_dragContainer->color.setValue(SbColor(0.95f, 0.45f, 0.10f));
    m_dragContainer->visible.setValue(true);
    if (auto* dragger = m_dragContainer->getDragger()) {
        dragger->geometryScale.setValue(SbVec3f(1.2f, 1.2f, 1.2f));
        dragger->addStartCallback(&LiveSectionOverlay::onDraggerStartCB, this);
        dragger->addMotionCallback(&LiveSectionOverlay::onDraggerMotionCB, this);
        dragger->addFinishCallback(&LiveSectionOverlay::onDraggerFinishCB, this);
    }
    m_gizmoSwitch->addChild(m_dragContainer);

    m_overlayRoot->addChild(m_capGroup);
    m_overlayRoot->addChild(m_frameGroup);
    m_overlayRoot->addChild(m_gizmoSwitch);

    // Insert overlayRoot BEFORE clipPlane so caps, outlines, and the 3D arrow are NEVER clipped.
    int insertIdx = 0;
    if (auto* editingRoot = viewer->getEditingRoot()) {
        const int idx = m_sceneRoot->findChild(editingRoot);
        if (idx >= 0) {
            insertIdx = idx + 1;
        }
    }
    m_sceneRoot->insertChild(m_clipPlane, insertIdx);
    m_sceneRoot->insertChild(m_overlayRoot, insertIdx);
}

void LiveSectionOverlay::detachSceneNodes()
{
    if (m_sceneRoot) {
        if (m_overlayRoot && m_sceneRoot->findChild(m_overlayRoot) >= 0) {
            m_sceneRoot->removeChild(m_overlayRoot);
        }
        if (m_clipPlane && m_sceneRoot->findChild(m_clipPlane) >= 0) {
            m_sceneRoot->removeChild(m_clipPlane);
        }
        m_sceneRoot->unref();
        m_sceneRoot = nullptr;
    }
    if (m_overlayRoot) {
        m_overlayRoot->unref();
        m_overlayRoot = nullptr;
    }
    if (m_clipPlane) {
        m_clipPlane->unref();
        m_clipPlane = nullptr;
    }
    m_capGroup = nullptr;
    m_frameGroup = nullptr;
    m_gizmoSwitch = nullptr;
    m_dragContainer = nullptr;
}

void LiveSectionOverlay::collectSceneMeshes()
{
    m_meshGroups.clear();
    m_modelBounds.makeEmpty();
    if (!m_view || !m_view->getViewer() || !m_sceneRoot) {
        return;
    }

    // Temporarily disable our clip plane and overlay during geometry capture
    const bool prevClipOn = m_clipPlane ? m_clipPlane->on.getValue() : false;
    if (m_clipPlane) {
        m_clipPlane->on.setValue(false);
    }
    const int prevGizmo = m_gizmoSwitch ? m_gizmoSwitch->whichChild.getValue() : SO_SWITCH_NONE;
    if (m_gizmoSwitch) {
        m_gizmoSwitch->whichChild.setValue(SO_SWITCH_NONE);
    }

    View3DInventorViewer* viewer = m_view->getViewer();
    SoGetBoundingBoxAction bboxAction(viewer->getSoRenderManager()->getViewportRegion());
    bboxAction.apply(m_sceneRoot);
    m_modelBounds = bboxAction.getBoundingBox();

    MeshCollectContext ctx;
    ctx.skipNode = m_overlayRoot;
    ctx.skipGizmo = m_gizmoSwitch;

    SoCallbackAction cbAction(viewer->getSoRenderManager()->getViewportRegion());
    cbAction.addTriangleCallback(SoShape::getClassTypeId(), &collectTriangleCB, &ctx);
    cbAction.apply(m_sceneRoot);

    m_meshGroups = std::move(ctx.groups);

    // Refine bounds tightly from collected mesh triangles if available
    SbBox3f meshBox;
    for (const auto& grp : m_meshGroups) {
        for (const auto& tri : grp.triangles) {
            meshBox.extendBy(tri.a);
            meshBox.extendBy(tri.b);
            meshBox.extendBy(tri.c);
        }
    }
    if (!meshBox.isEmpty()) {
        m_modelBounds = meshBox;
    }

    if (m_gizmoSwitch) {
        m_gizmoSwitch->whichChild.setValue(prevGizmo);
    }
    if (m_clipPlane) {
        m_clipPlane->on.setValue(prevClipOn);
    }
}

void LiveSectionOverlay::refreshMeshCache()
{
    if (!m_active) {
        return;
    }
    collectSceneMeshes();
    updateClipAndCaps();
}

void LiveSectionOverlay::setPlanePreset(PlanePreset preset)
{
    m_preset = preset;
    m_tiltUDeg = 0.0;
    m_tiltVDeg = 0.0;
    m_flipped = false;

    SbVec3f center(0.0f, 0.0f, 0.0f);
    float sx = 100.0f;
    float sy = 100.0f;
    float sz = 100.0f;
    if (!m_modelBounds.isEmpty()) {
        center = m_modelBounds.getCenter();
        m_modelBounds.getSize(sx, sy, sz);
    }

    m_baseOrigin = center;
    float span = 100.0f;
    switch (preset) {
        case PlanePreset::XY:
            m_baseNormal.setValue(0.0f, 0.0f, 1.0f);
            span = std::max(sz, 10.0f);
            break;
        case PlanePreset::XZ:
            m_baseNormal.setValue(0.0f, -1.0f, 0.0f);
            span = std::max(sy, 10.0f);
            break;
        case PlanePreset::YZ:
            m_baseNormal.setValue(1.0f, 0.0f, 0.0f);
            span = std::max(sx, 10.0f);
            break;
        case PlanePreset::CustomFace:
            span = std::max({sx, sy, sz, 10.0f});
            break;
    }

    const double halfSpan = static_cast<double>(span) * 0.6;
    m_offsetMin = -halfSpan;
    m_offsetMax = halfSpan;
    m_offset = 0.0;

    m_updatingControls = true;
    m_btnXY->setChecked(preset == PlanePreset::XY);
    m_btnXZ->setChecked(preset == PlanePreset::XZ);
    m_btnYZ->setChecked(preset == PlanePreset::YZ);
    m_updatingControls = false;

    syncOffsetControlsFromValue();
    syncTiltControlsFromValue();
    updateClipAndCaps();
}

LiveSectionOverlay::PlanePreset LiveSectionOverlay::planePreset() const
{
    return m_preset;
}

void LiveSectionOverlay::setOffset(double offsetMm)
{
    m_offset = offsetMm;
    if (m_offset < m_offsetMin) {
        m_offsetMin = m_offset;
    }
    if (m_offset > m_offsetMax) {
        m_offsetMax = m_offset;
    }
    syncOffsetControlsFromValue();
    updateClipAndCaps();
}

double LiveSectionOverlay::offset() const
{
    return m_offset;
}

void LiveSectionOverlay::setTiltAngles(double tiltUDeg, double tiltVDeg)
{
    m_tiltUDeg = std::clamp(tiltUDeg, -89.0, 89.0);
    m_tiltVDeg = std::clamp(tiltVDeg, -89.0, 89.0);
    syncTiltControlsFromValue();
    updateClipAndCaps();
}

double LiveSectionOverlay::tiltU() const
{
    return m_tiltUDeg;
}

double LiveSectionOverlay::tiltV() const
{
    return m_tiltVDeg;
}

void LiveSectionOverlay::flipNormal()
{
    m_flipped = !m_flipped;
    updateClipAndCaps();
}

bool LiveSectionOverlay::isFlipped() const
{
    return m_flipped;
}

void LiveSectionOverlay::setShowCap(bool show)
{
    m_showCap = show;
    if (m_btnCap && m_btnCap->isChecked() != show) {
        m_btnCap->setChecked(show);
    }
    rebuildCapNodes();
}

bool LiveSectionOverlay::showCap() const
{
    return m_showCap;
}

void LiveSectionOverlay::setShowHatch(bool show)
{
    m_showHatch = show;
    if (m_btnHatch && m_btnHatch->isChecked() != show) {
        m_btnHatch->setChecked(show);
    }
    rebuildCapNodes();
}

bool LiveSectionOverlay::showHatch() const
{
    return m_showHatch;
}

void LiveSectionOverlay::setShowGizmo(bool show)
{
    m_showGizmo = show;
    if (m_btnGizmo && m_btnGizmo->isChecked() != show) {
        m_btnGizmo->setChecked(show);
    }
    if (m_gizmoSwitch) {
        m_gizmoSwitch->whichChild.setValue(m_showGizmo ? SO_SWITCH_ALL : SO_SWITCH_NONE);
    }
}

bool LiveSectionOverlay::showGizmo() const
{
    return m_showGizmo;
}

void LiveSectionOverlay::setPickFaceMode(bool enabled)
{
    if (m_pickFaceMode == enabled) {
        return;
    }
    m_pickFaceMode = enabled;
    if (m_btnPickFace && m_btnPickFace->isChecked() != enabled) {
        m_btnPickFace->setChecked(enabled);
    }
    if (enabled) {
        attachSelection();
        m_statusLabel->setText(tr("Click planar face…"));
        m_statusLabel->show();
    }
    else {
        detachSelection();
        m_statusLabel->hide();
    }
    adjustSize();
}

bool LiveSectionOverlay::isPickFaceMode() const
{
    return m_pickFaceMode;
}

SbVec3f LiveSectionOverlay::currentNormal() const
{
    SbVec3f n = m_baseNormal;
    if (n.length() < 1e-6f) {
        n.setValue(0.0f, 0.0f, 1.0f);
    }
    else {
        n.normalize();
    }

    if (std::abs(m_tiltUDeg) > 1e-4 || std::abs(m_tiltVDeg) > 1e-4) {
        SbVec3f u;
        SbVec3f v;
        SectionMeshSlicer::computePlaneBasis(n, u, v);
        const SbRotation rotU(u, static_cast<float>(m_tiltUDeg * kPi / 180.0));
        const SbRotation rotV(v, static_cast<float>(m_tiltVDeg * kPi / 180.0));
        const SbRotation combined = rotV * rotU;
        combined.multVec(n, n);
        n.normalize();
    }

    if (m_flipped) {
        n = -n;
    }
    return n;
}

SbVec3f LiveSectionOverlay::currentPlaneOrigin() const
{
    const SbVec3f n = currentNormal();
    return m_baseOrigin + n * static_cast<float>(m_offset);
}

void LiveSectionOverlay::updateClipAndCaps()
{
    if (!m_active || !m_clipPlane) {
        return;
    }
    const SbVec3f origin = currentPlaneOrigin();
    const SbVec3f normal = currentNormal();

    // SoClipPlane keeps the half-space where dot(p, planeNormal) - dist >= 0.
    // Using -normal keeps the side behind the section arrow so the user looks directly at the cut face.
    const SbVec3f keepNormal = -normal;
    const float keepDist = keepNormal.dot(origin);
    m_clipPlane->plane.setValue(SbPlane(keepNormal, keepDist));

    rebuildCapNodes();
    updatePlaneFrameAndGizmo();
}

void LiveSectionOverlay::rebuildCapNodes()
{
    if (!m_capGroup) {
        return;
    }
    m_capGroup->removeAllChildren();
    if (!m_active || (!m_showCap && !m_showHatch)) {
        return;
    }

    const SbVec3f origin = currentPlaneOrigin();
    const SbVec3f normal = currentNormal();

    float sx = 100.0f;
    float sy = 100.0f;
    float sz = 100.0f;
    if (!m_modelBounds.isEmpty()) {
        m_modelBounds.getSize(sx, sy, sz);
    }
    const float diag = std::max(std::sqrt(sx * sx + sy * sy + sz * sz), 10.0f);
    const float capBias = diag * 4e-4f;
    const float hatchSpacing = m_showHatch ? std::max(diag / 36.0f, 0.5f) : 0.0f;

    auto* hints = new SoShapeHints();
    hints->vertexOrdering.setValue(SoShapeHints::COUNTERCLOCKWISE);
    hints->shapeType.setValue(SoShapeHints::UNKNOWN_SHAPE_TYPE);
    m_capGroup->addChild(hints);

    for (const auto& grp : m_meshGroups) {
        const SectionSliceResult slice
            = SectionMeshSlicer::sliceGroup(grp, origin, normal, hatchSpacing, capBias);

        // 1. Filled solid cap polygons
        if (m_showCap && !slice.capVertices.empty() && !slice.capIndices.empty()) {
            auto* sep = new SoSeparator();
            auto* light = new SoLightModel();
            light->model.setValue(SoLightModel::BASE_COLOR);
            sep->addChild(light);

            auto* mat = new SoMaterial();
            mat->diffuseColor.setValue(slice.capColor);
            mat->transparency.setValue(0.08f);
            sep->addChild(mat);

            auto* coords = new SoCoordinate3();
            coords->point.setValues(
                0,
                static_cast<int>(slice.capVertices.size()),
                slice.capVertices.data()
            );
            sep->addChild(coords);

            auto* faces = new SoIndexedFaceSet();
            faces->coordIndex.setValues(
                0,
                static_cast<int>(slice.capIndices.size()),
                slice.capIndices.data()
            );
            sep->addChild(faces);
            m_capGroup->addChild(sep);
        }

        // 2. Diagonal hatch lines
        if (m_showHatch && slice.hatchSegmentPoints.size() >= 2) {
            auto* sep = new SoSeparator();
            auto* light = new SoLightModel();
            light->model.setValue(SoLightModel::BASE_COLOR);
            sep->addChild(light);

            auto* mat = new SoMaterial();
            // Slightly darker shade of the cap tint for crisp engineering hatch lines
            float r = 0.0f;
            float g = 0.0f;
            float b = 0.0f;
            slice.capColor.getValue(r, g, b);
            mat->diffuseColor.setValue(SbColor(r * 0.45f, g * 0.45f, b * 0.45f));
            sep->addChild(mat);

            auto* style = new SoDrawStyle();
            style->lineWidth.setValue(1.0f);
            sep->addChild(style);

            auto* coords = new SoCoordinate3();
            coords->point.setValues(
                0,
                static_cast<int>(slice.hatchSegmentPoints.size()),
                slice.hatchSegmentPoints.data()
            );
            sep->addChild(coords);

            const int segCount = static_cast<int>(slice.hatchSegmentPoints.size() / 2);
            std::vector<int32_t> counts(static_cast<std::size_t>(segCount), 2);
            auto* lines = new SoLineSet();
            lines->numVertices.setValues(0, segCount, counts.data());
            sep->addChild(lines);
            m_capGroup->addChild(sep);
        }

        // 3. Crisp dark section outlines
        if (!slice.outlinePoints.empty() && !slice.outlineVertexCounts.empty()) {
            auto* sep = new SoSeparator();
            auto* light = new SoLightModel();
            light->model.setValue(SoLightModel::BASE_COLOR);
            sep->addChild(light);

            auto* mat = new SoMaterial();
            mat->diffuseColor.setValue(SbColor(0.10f, 0.14f, 0.22f));
            sep->addChild(mat);

            auto* style = new SoDrawStyle();
            style->lineWidth.setValue(2.0f);
            sep->addChild(style);

            auto* coords = new SoCoordinate3();
            coords->point.setValues(
                0,
                static_cast<int>(slice.outlinePoints.size()),
                slice.outlinePoints.data()
            );
            sep->addChild(coords);

            auto* lines = new SoLineSet();
            lines->numVertices.setValues(
                0,
                static_cast<int>(slice.outlineVertexCounts.size()),
                slice.outlineVertexCounts.data()
            );
            sep->addChild(lines);
            m_capGroup->addChild(sep);
        }
    }
}

void LiveSectionOverlay::updatePlaneFrameAndGizmo()
{
    const SbVec3f origin = currentPlaneOrigin();
    const SbVec3f normal = currentNormal();

    if (m_frameGroup) {
        m_frameGroup->removeAllChildren();
        SbVec3f u;
        SbVec3f v;
        SectionMeshSlicer::computePlaneBasis(normal, u, v);

        float sx = 100.0f;
        float sy = 100.0f;
        float sz = 100.0f;
        if (!m_modelBounds.isEmpty()) {
            m_modelBounds.getSize(sx, sy, sz);
        }
        const float halfW = std::max(std::sqrt(sx * sx + sy * sy + sz * sz) * 0.58f, 12.0f);

        const SbVec3f framePts[5] = {
            origin - u * halfW - v * halfW,
            origin + u * halfW - v * halfW,
            origin + u * halfW + v * halfW,
            origin - u * halfW + v * halfW,
            origin - u * halfW - v * halfW,
        };

        auto* light = new SoLightModel();
        light->model.setValue(SoLightModel::BASE_COLOR);
        m_frameGroup->addChild(light);

        auto* mat = new SoMaterial();
        mat->diffuseColor.setValue(SbColor(0.15f, 0.45f, 0.92f));
        m_frameGroup->addChild(mat);

        auto* style = new SoDrawStyle();
        style->lineWidth.setValue(1.25f);
        style->linePattern.setValue(0xF0F0);
        m_frameGroup->addChild(style);

        auto* coords = new SoCoordinate3();
        coords->point.setValues(0, 5, framePts);
        m_frameGroup->addChild(coords);

        auto* lines = new SoLineSet();
        lines->numVertices.setValue(5);
        m_frameGroup->addChild(lines);
    }

    if (m_dragContainer) {
        m_dragContainer->translation.setValue(origin);
        m_dragContainer->setPointerDirection(normal);
    }
}

void LiveSectionOverlay::syncOffsetControlsFromValue()
{
    m_updatingControls = true;
    const double span = std::max(m_offsetMax - m_offsetMin, 1e-6);
    const double t = std::clamp((m_offset - m_offsetMin) / span, 0.0, 1.0);
    if (m_offsetSlider) {
        m_offsetSlider->setValue(static_cast<int>(std::llround(t * kSliderSteps)));
    }
    if (m_offsetSpin) {
        m_offsetSpin->setSingleStep(std::max(0.1, span / 100.0));
        m_offsetSpin->setValue(m_offset);
    }
    m_updatingControls = false;
}

void LiveSectionOverlay::syncTiltControlsFromValue()
{
    m_updatingControls = true;
    if (m_tiltUSpin) {
        m_tiltUSpin->setValue(m_tiltUDeg);
    }
    if (m_tiltVSpin) {
        m_tiltVSpin->setValue(m_tiltVDeg);
    }
    m_updatingControls = false;
}

void LiveSectionOverlay::applyCustomFacePlane(const SbVec3f& origin, const SbVec3f& normal)
{
    m_preset = PlanePreset::CustomFace;
    m_baseOrigin = origin;
    m_baseNormal = normal;
    if (m_baseNormal.length() > 1e-6f) {
        m_baseNormal.normalize();
    }
    else {
        m_baseNormal.setValue(0.0f, 0.0f, 1.0f);
    }
    m_offset = 0.0;
    m_tiltUDeg = 0.0;
    m_tiltVDeg = 0.0;
    m_flipped = false;

    float sx = 100.0f;
    float sy = 100.0f;
    float sz = 100.0f;
    if (!m_modelBounds.isEmpty()) {
        m_modelBounds.getSize(sx, sy, sz);
    }
    const double halfSpan = std::max({sx, sy, sz, 20.0f}) * 0.6;
    m_offsetMin = -halfSpan;
    m_offsetMax = halfSpan;

    m_updatingControls = true;
    m_btnXY->setChecked(false);
    m_btnXZ->setChecked(false);
    m_btnYZ->setChecked(false);
    m_updatingControls = false;

    syncOffsetControlsFromValue();
    syncTiltControlsFromValue();
    updateClipAndCaps();
}

void LiveSectionOverlay::onSelectionChanged(const SelectionChanges& msg)
{
    if (!m_active || !m_pickFaceMode || msg.Type != SelectionChanges::AddSelection) {
        return;
    }
    if (!msg.pDocName || !msg.pObjectName || !msg.pSubName) {
        return;
    }
    const std::string sub(msg.pSubName);
    if (sub.find("Face") == std::string::npos) {
        return;
    }

    // Query face center + normal via FreeCAD Python API (keeps Gui decoupled from OCCT)
    try {
        Base::PyGILStateLocker lock;
        std::ostringstream py;
        py << "import FreeCAD\n"
           << "_doc = FreeCAD.getDocument(" << std::quoted(msg.pDocName) << ")\n"
           << "_obj = _doc.getObject(" << std::quoted(msg.pObjectName) << ") if _doc else None\n"
           << "_sub = _obj.getSubObject(" << std::quoted(msg.pSubName) << ", retType=1) if _obj else None\n"
           << "_res = None\n"
           << "if _sub is not None and hasattr(_sub, 'normalAt') and hasattr(_sub, 'CenterOfMass'):\n"
           << "    _uv = _sub.Surface.parameter(_sub.CenterOfMass)\n"
           << "    _n = _sub.normalAt(_uv[0], _uv[1])\n"
           << "    _c = _sub.CenterOfMass\n"
           << "    _res = (_c.x, _c.y, _c.z, _n.x, _n.y, _n.z)\n";

        Py::Dict locals;
        Base::Interpreter().runStringArg("%s", py.str().c_str());
        Py::Module mainMod(PyImport_AddModule("__main__"));
        Py::Object res = mainMod.getAttr("_res");
        if (res.isTuple()) {
            Py::Tuple tup(res);
            if (tup.size() == 6) {
                const SbVec3f origin(
                    static_cast<float>(static_cast<double>(Py::Float(tup[0]))),
                    static_cast<float>(static_cast<double>(Py::Float(tup[1]))),
                    static_cast<float>(static_cast<double>(Py::Float(tup[2])))
                );
                const SbVec3f normal(
                    static_cast<float>(static_cast<double>(Py::Float(tup[3]))),
                    static_cast<float>(static_cast<double>(Py::Float(tup[4]))),
                    static_cast<float>(static_cast<double>(Py::Float(tup[5])))
                );
                setPickFaceMode(false);
                applyCustomFacePlane(origin, normal);
            }
        }
    }
    catch (...) {
        setPickFaceMode(false);
    }
}

void LiveSectionOverlay::freezeSectionToDocument()
{
    if (!m_active) {
        return;
    }
    const SbVec3f origin = currentPlaneOrigin();
    const SbVec3f normal = currentNormal();

    std::ostringstream py;
    py << "import FreeCAD, Part\n"
       << "_doc = FreeCAD.ActiveDocument\n"
       << "if _doc:\n"
       << "    _doc.openTransaction('Freeze Section')\n"
       << "    _n = FreeCAD.Vector(" << normal[0] << ", " << normal[1] << ", " << normal[2] << ")\n"
       << "    _o = FreeCAD.Vector(" << origin[0] << ", " << origin[1] << ", " << origin[2] << ")\n"
       << "    _d = _o.dot(_n)\n"
       << "    _wires = []\n"
       << "    for _obj in _doc.Objects:\n"
       << "        if getattr(_obj, 'ViewObject', None) and _obj.ViewObject.Visibility and hasattr(_obj, 'Shape') and not _obj.Shape.isNull() and _obj.Shape.Solids:\n"
       << "            try:\n"
       << "                _sl = _obj.Shape.slice(_n, _d)\n"
       << "                if _sl:\n"
       << "                    _wires.extend(_sl)\n"
       << "            except Exception:\n"
       << "                pass\n"
       << "    if _wires:\n"
       << "        _feat = _doc.addObject('Part::Feature', 'FrozenSection')\n"
       << "        _feat.Shape = Part.makeCompound(_wires)\n"
       << "        _doc.recompute()\n"
       << "    _doc.commitTransaction()\n";

    Command::runCommand(Command::App, py.str().c_str());
}

void LiveSectionOverlay::onDraggerStartCB(void* userData, SoDragger* /*dragger*/)
{
    auto* self = static_cast<LiveSectionOverlay*>(userData);
    if (!self) {
        return;
    }
    self->m_dragStartOffset = self->m_offset;
}

void LiveSectionOverlay::onDraggerMotionCB(void* userData, SoDragger* dragger)
{
    auto* self = static_cast<LiveSectionOverlay*>(userData);
    auto* linear = dynamic_cast<SoLinearDragger*>(dragger);
    if (!self || !linear || !self->m_active) {
        return;
    }
    // SoLinearDragger translates along its local +Y axis (rotated to currentNormal by container)
    const SbVec3f localDelta = linear->translation.getValue();
    const double delta = static_cast<double>(localDelta[1]);
    self->m_offset = self->m_dragStartOffset + delta;
    if (self->m_offset < self->m_offsetMin) {
        self->m_offsetMin = self->m_offset;
    }
    if (self->m_offset > self->m_offsetMax) {
        self->m_offsetMax = self->m_offset;
    }
    self->syncOffsetControlsFromValue();

    // Update clip plane & cap geometry live without resetting dragger local translation mid-drag
    if (self->m_clipPlane) {
        const SbVec3f origin = self->currentPlaneOrigin();
        const SbVec3f normal = self->currentNormal();
        const SbVec3f keepNormal = -normal;
        self->m_clipPlane->plane.setValue(SbPlane(keepNormal, keepNormal.dot(origin)));
        self->rebuildCapNodes();
    }
}

void LiveSectionOverlay::onDraggerFinishCB(void* userData, SoDragger* dragger)
{
    auto* self = static_cast<LiveSectionOverlay*>(userData);
    auto* linear = dynamic_cast<SoLinearDragger*>(dragger);
    if (!self || !linear) {
        return;
    }
    linear->translation.setValue(SbVec3f(0.0f, 0.0f, 0.0f));
    self->updatePlaneFrameAndGizmo();
}

void LiveSectionOverlay::updateGeometryInRect(const QRect& hostRect, int topOffset)
{
    if (isHidden() || !hostRect.isValid()) {
        return;
    }
    adjustSize();
    const QSize sz = sizeHint();
    if (!m_userDraggedPill) {
        const int x = hostRect.left() + std::max(8, (hostRect.width() - sz.width()) / 2);
        const int y = hostRect.top() + std::max(8, topOffset);
        setGeometry(QRect(QPoint(x, y), sz));
    }
    else {
        const int clampedX = std::clamp(x(), hostRect.left() + 4, std::max(hostRect.left() + 4, hostRect.right() - sz.width() - 4));
        const int clampedY = std::clamp(y(), hostRect.top() + 4, std::max(hostRect.top() + 4, hostRect.bottom() - sz.height() - 4));
        setGeometry(QRect(QPoint(clampedX, clampedY), sz));
    }
    raise();
}

void LiveSectionOverlay::mousePressEvent(QMouseEvent* event)
{
    if (event->button() == Qt::LeftButton) {
        m_draggingPill = true;
        m_dragOffset = event->globalPosition().toPoint() - frameGeometry().topLeft();
        event->accept();
        return;
    }
    QFrame::mousePressEvent(event);
}

void LiveSectionOverlay::mouseMoveEvent(QMouseEvent* event)
{
    if (m_draggingPill && (event->buttons() & Qt::LeftButton)) {
        m_userDraggedPill = true;
        move(event->globalPosition().toPoint() - m_dragOffset);
        event->accept();
        return;
    }
    QFrame::mouseMoveEvent(event);
}

void LiveSectionOverlay::mouseReleaseEvent(QMouseEvent* event)
{
    if (event->button() == Qt::LeftButton && m_draggingPill) {
        m_draggingPill = false;
        event->accept();
        return;
    }
    QFrame::mouseReleaseEvent(event);
}

}  // namespace Gui
