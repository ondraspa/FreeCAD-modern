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

#include <QGraphicsLineItem>
#include <QGraphicsPathItem>
#include <QGraphicsRectItem>
#include <QGraphicsSimpleTextItem>

#include <Base/Vector3D.h>
#include <Mod/Drawing/DrawingGlobal.h>
#include <Mod/TechDraw/Gui/TechDrawHandler.h>

#include "DrawingSnapHelper.h"

namespace App
{
class Document;
}

namespace TechDraw
{
class DrawViewPart;
}  // namespace TechDraw

namespace DrawingGui
{

class TaskSectionViewOptions;

/**
 * Interactive tool-first 2D Section View handler with live PropertyManager options,
 * full geometry snapping (endpoints, hole centers, midpoints, quadrants, edges),
 * and Simple or Stepped Offset section modes.
 */
class DrawingGuiExport HandlerSectionView: public TechDrawGui::TechDrawHandler
{
public:
    enum class CutOrientation
    {
        Vertical,
        Horizontal,
        Angular,
    };

    enum class CutType
    {
        Simple,
        SteppedOffset,
    };

    explicit HandlerSectionView(TechDraw::DrawViewPart* baseView = nullptr);
    ~HandlerSectionView() override;

    void setCutType(CutType type);
    void setCutOrientation(CutOrientation orient);
    void flipDirection();
    void finishSteppedPath();

    void activated() override;
    void deactivated() override;

    void mouseMoveEvent(QMouseEvent* event) override;
    void mouseReleaseEvent(QMouseEvent* event) override;
    void keyPressEvent(QKeyEvent* event) override;

private:
    enum class Stage
    {
        PickOrigin,
        PickAnglePoint,
        PickSteppedPoints,
        PlaceSectionView,
    };

    void createPreviewItems();
    void clearPreviewItems();
    void openPropertyManager();
    void closePropertyManager();
    TechDraw::DrawViewPart* findViewPartAtScenePos(const QPointF& scenePos) const;
    Base::Vector3d computeCutNormal2D() const;
    void updatePreview(const QPointF& cursorScenePos);
    std::string nextSectionSymbol();

    TechDraw::DrawViewPart* m_baseView {nullptr};
    App::Document* m_ownerDoc {nullptr};
    Stage m_stage {Stage::PickOrigin};
    CutType m_cutType {CutType::Simple};
    CutOrientation m_cutOrientation {CutOrientation::Vertical};
    bool m_flipDirection {false};

    QPointF m_originScene;
    QPointF m_anglePtScene;
    std::vector<QPointF> m_steppedPointsScene;
    QPointF m_lastCursorScene;

    QGraphicsLineItem* m_cutLine {nullptr};
    QGraphicsPathItem* m_steppedPath {nullptr};
    QGraphicsLineItem* m_alignGuide {nullptr};
    QGraphicsRectItem* m_ghostRect {nullptr};
    QGraphicsSimpleTextItem* m_ghostLabel {nullptr};
    SnapIndicatorOverlay m_snapOverlay;
    TaskSectionViewOptions* m_taskDialog {nullptr};
};

}  // namespace DrawingGui
