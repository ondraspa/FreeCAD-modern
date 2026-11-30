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
#include <vector>

#include <QGraphicsObject>
#include <QPointF>

#include <Mod/Drawing/DrawingGlobal.h>

namespace TechDraw
{
class DrawPage;
class DrawView;
class DrawViewBalloon;
}  // namespace TechDraw

namespace TechDrawGui
{
class QGSPage;
}

namespace DrawingGui
{

/**
 * Interactive draggable Magnetic Alignment Line on a TechDraw QGSPage.
 *
 * Renders a subtle dashed alignment rail with two circular end-handles passing through
 * a group of attached DrawViewBalloons. Dragging either end handle rotates/resizes the
 * rail and dragging the rail translates all attached balloons smoothly in lockstep,
 * updating their dynamic MagneticLineStart/MagneticLineEnd properties for full .FCStd
 * compatibility.
 */
class DrawingGuiExport QGMagneticLine: public QGraphicsObject
{
    Q_OBJECT

public:
    QGMagneticLine(
        const std::string& docName,
        const std::string& sourceViewName,
        std::vector<std::string> balloonNames,
        const QPointF& p1Scene,
        const QPointF& p2Scene,
        QGraphicsItem* parent = nullptr
    );
    ~QGMagneticLine() override = default;

    QRectF boundingRect() const override;
    QPainterPath shape() const override;
    void paint(QPainter* painter, const QStyleOptionGraphicsItem* option, QWidget* widget) override;

    void setEndpointsScene(const QPointF& p1Scene, const QPointF& p2Scene);
    QPointF startScene() const { return m_p1; }
    QPointF endScene() const { return m_p2; }

    /// Scan all DrawViewBalloons on page that carry MagneticLineStart/End metadata and
    /// create or refresh interactive QGMagneticLine items on scene.
    static void syncForPage(TechDrawGui::QGSPage* scene, TechDraw::DrawPage* page);

    /// Remove all QGMagneticLine items currently attached to scene.
    static void clearFromScene(TechDrawGui::QGSPage* scene);

protected:
    void hoverMoveEvent(QGraphicsSceneHoverEvent* event) override;
    void hoverLeaveEvent(QGraphicsSceneHoverEvent* event) override;
    void mousePressEvent(QGraphicsSceneMouseEvent* event) override;
    void mouseMoveEvent(QGraphicsSceneMouseEvent* event) override;
    void mouseReleaseEvent(QGraphicsSceneMouseEvent* event) override;

private:
    enum class DragPart
    {
        None,
        StartHandle,
        EndHandle,
        LineBody,
    };

    DragPart hitTestPart(const QPointF& scenePos) const;
    void applyBalloonsToLine();

    std::string m_docName;
    std::string m_sourceViewName;
    std::vector<std::string> m_balloonNames;

    QPointF m_p1;
    QPointF m_p2;
    DragPart m_dragPart {DragPart::None};
    DragPart m_hoverPart {DragPart::None};
    QPointF m_dragStartScene;
    QPointF m_dragOrigP1;
    QPointF m_dragOrigP2;
    bool m_inTransaction {false};
};

}  // namespace DrawingGui
