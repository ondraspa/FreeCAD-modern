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

#include <vector>

#include <QFrame>
#include <QPoint>
#include <QPointer>
#include <QRect>
#include <fastsignals/signal.h>

#include <Inventor/SbBox3f.h>
#include <Inventor/SbVec3f.h>

#include <FCGlobal.h>
#include <Gui/Selection/Selection.h>

#include "SectionMeshSlicer.h"

class QDoubleSpinBox;
class QLabel;
class QSlider;
class QToolButton;
class SoClipPlane;
class SoDragger;
class SoGroup;
class SoSeparator;
class SoSwitch;

namespace Gui
{

class SoLinearDraggerContainer;
class View3DInventor;

/**
 * Real-time capped 3D section view with GPU SoClipPlane, fast tessellation-sliced
 * solid caps/outlines/hatching, interactive 3D drag arrow gizmo, plane presets
 * (XY / XZ / YZ / Pick Face / Flip), tilt angles, and Freeze Section.
 */
class GuiExport LiveSectionOverlay: public QFrame, public SelectionObserver
{
    Q_OBJECT

public:
    enum class PlanePreset
    {
        XY,
        XZ,
        YZ,
        CustomFace,
    };

    explicit LiveSectionOverlay(QWidget* parent = nullptr);
    ~LiveSectionOverlay() override;

    bool isActive() const;
    void activate(View3DInventor* view);
    void deactivate();
    void toggle(View3DInventor* view);

    void setPlanePreset(PlanePreset preset);
    PlanePreset planePreset() const;

    void setOffset(double offsetMm);
    double offset() const;

    void setTiltAngles(double tiltUDeg, double tiltVDeg);
    double tiltU() const;
    double tiltV() const;

    void flipNormal();
    bool isFlipped() const;

    void setShowCap(bool show);
    bool showCap() const;

    void setShowHatch(bool show);
    bool showHatch() const;

    void setShowGizmo(bool show);
    bool showGizmo() const;

    void setPickFaceMode(bool enabled);
    bool isPickFaceMode() const;

    SbVec3f currentNormal() const;
    SbVec3f currentPlaneOrigin() const;

    void refreshMeshCache();
    void updateGeometryInRect(const QRect& hostRect, int topOffset = 10);

Q_SIGNALS:
    void activeStateChanged(bool active);

protected:
    void mousePressEvent(QMouseEvent* event) override;
    void mouseMoveEvent(QMouseEvent* event) override;
    void mouseReleaseEvent(QMouseEvent* event) override;
    void onSelectionChanged(const SelectionChanges& msg) override;

private:
    void setupUi();
    void attachSceneNodes();
    void detachSceneNodes();
    void collectSceneMeshes();
    void updateClipAndCaps();
    void rebuildCapNodes();
    void updatePlaneFrameAndGizmo();
    void syncOffsetControlsFromValue();
    void syncTiltControlsFromValue();
    void applyCustomFacePlane(const SbVec3f& origin, const SbVec3f& normal);
    void freezeSectionToDocument();

    static void onDraggerStartCB(void* userData, SoDragger* dragger);
    static void onDraggerMotionCB(void* userData, SoDragger* dragger);
    static void onDraggerFinishCB(void* userData, SoDragger* dragger);

    QPointer<View3DInventor> m_view;
    SoGroup* m_sceneRoot {nullptr};
    SoClipPlane* m_clipPlane {nullptr};
    SoSeparator* m_overlayRoot {nullptr};
    SoSeparator* m_capGroup {nullptr};
    SoSeparator* m_frameGroup {nullptr};
    SoSwitch* m_gizmoSwitch {nullptr};
    SoLinearDraggerContainer* m_dragContainer {nullptr};

    bool m_active {false};
    bool m_updatingControls {false};
    bool m_pickFaceMode {false};
    bool m_flipped {false};
    bool m_showCap {true};
    bool m_showHatch {true};
    bool m_showGizmo {true};
    bool m_userDraggedPill {false};
    bool m_draggingPill {false};
    QPoint m_dragOffset;

    PlanePreset m_preset {PlanePreset::XY};
    SbVec3f m_baseOrigin {0.0f, 0.0f, 0.0f};
    SbVec3f m_baseNormal {0.0f, 0.0f, 1.0f};
    SbBox3f m_modelBounds;
    double m_offsetMin {-50.0};
    double m_offsetMax {50.0};
    double m_offset {0.0};
    double m_dragStartOffset {0.0};
    double m_tiltUDeg {0.0};
    double m_tiltVDeg {0.0};

    std::vector<SectionMeshGroup> m_meshGroups;

    QToolButton* m_btnXY {nullptr};
    QToolButton* m_btnXZ {nullptr};
    QToolButton* m_btnYZ {nullptr};
    QToolButton* m_btnPickFace {nullptr};
    QToolButton* m_btnFlip {nullptr};
    QSlider* m_offsetSlider {nullptr};
    QDoubleSpinBox* m_offsetSpin {nullptr};
    QDoubleSpinBox* m_tiltUSpin {nullptr};
    QDoubleSpinBox* m_tiltVSpin {nullptr};
    QToolButton* m_btnCap {nullptr};
    QToolButton* m_btnHatch {nullptr};
    QToolButton* m_btnGizmo {nullptr};
    QToolButton* m_btnFreeze {nullptr};
    QToolButton* m_btnClose {nullptr};
    QLabel* m_statusLabel {nullptr};

    fastsignals::scoped_connection m_connRecomputed;
};

}  // namespace Gui
