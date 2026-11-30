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

#include <QGraphicsEllipseItem>
#include <QGraphicsLineItem>
#include <QGraphicsPathItem>
#include <QGraphicsSimpleTextItem>
#include <QPointF>
#include <QString>

#include <Mod/Drawing/DrawingGlobal.h>

namespace TechDraw
{
class DrawPage;
class DrawViewPart;
}  // namespace TechDraw

namespace TechDrawGui
{
class QGSPage;
}

namespace DrawingGui
{

enum class SnapKind
{
    None,
    Endpoint,
    Center,
    Midpoint,
    Quadrant,
    Edge,
    ViewBorder,
    ViewCenter,
    SheetAlignment,
};

struct DrawingGuiExport SnapResult
{
    QPointF scenePos;
    SnapKind kind {SnapKind::None};
    QString label;
    bool snapped {false};

    bool hasGuideX {false};
    double guideX {0.0};
    double guideY0 {0.0};
    double guideY1 {0.0};

    bool hasGuideY {false};
    double guideY {0.0};
    double guideX0 {0.0};
    double guideX1 {0.0};
};

/**
 * Shared SolidWorks-style geometry & sheet snapping helper for Drawing handlers.
 *
 * Snaps cleanly in priority order to:
 *  1. Projected endpoints and arc/circle centers (plus view center)
 *  2. Edge midpoints and circle quadrant points (0/90/180/270 deg)
 *  3. Projected edge borders (nearest point on any visible line, arc, circle, or spline)
 *  4. View bounding-box borders and corners
 *  5. Sheet centerlines, sheet margins, and neighboring view alignment lines
 *
 * Holding Alt temporarily disables snapping.
 */
class DrawingGuiExport DrawingSnapHelper
{
public:
    static SnapResult snapToViewGeometry(
        TechDraw::DrawViewPart* dvp,
        const QPointF& cursorScenePos,
        double snapRadiusMm = 4.5,
        bool includeViewBorders = true
    );

    static SnapResult snapToSheetAndViews(
        TechDraw::DrawPage* page,
        TechDrawGui::QGSPage* scene,
        const QPointF& cursorScenePos,
        double halfWidthScene,
        double halfHeightScene,
        double snapRadiusMm = 5.0
    );

    static QString labelForKind(SnapKind kind);
};

/**
 * Reusable cosmetic snap marker & alignment guide overlay managed by Drawing handlers.
 */
class DrawingGuiExport SnapIndicatorOverlay
{
public:
    SnapIndicatorOverlay() = default;
    ~SnapIndicatorOverlay();

    SnapIndicatorOverlay(const SnapIndicatorOverlay&) = delete;
    SnapIndicatorOverlay& operator=(const SnapIndicatorOverlay&) = delete;

    void attachToScene(TechDrawGui::QGSPage* scene);
    void clear();
    void update(const SnapResult& snap);
    void hide();

private:
    QGraphicsPathItem* m_glyph {nullptr};
    QGraphicsSimpleTextItem* m_badge {nullptr};
    QGraphicsLineItem* m_guideX {nullptr};
    QGraphicsLineItem* m_guideY {nullptr};
};

}  // namespace DrawingGui
