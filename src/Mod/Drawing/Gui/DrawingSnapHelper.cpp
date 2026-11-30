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
#include <limits>

#include <QApplication>
#include <QBrush>
#include <QColor>
#include <QCoreApplication>
#include <QFont>
#include <QPainterPath>
#include <QPen>

#include <Mod/TechDraw/App/DrawPage.h>
#include <Mod/TechDraw/App/DrawViewPart.h>
#include <Mod/TechDraw/App/Geometry.h>
#include <Mod/TechDraw/Gui/QGIView.h>
#include <Mod/TechDraw/Gui/QGSPage.h>
#include <Mod/TechDraw/Gui/Rez.h>
#include <Mod/TechDraw/Gui/ZVALUE.h>

#include "DrawingSnapHelper.h"

namespace DrawingGui
{

namespace
{

QPointF viewGeomToScene(const QPointF& viewCenterScene, const Base::Vector3d& pt)
{
    return QPointF(
        viewCenterScene.x() + TechDrawGui::Rez::guiX(pt.x),
        viewCenterScene.y() + TechDrawGui::Rez::guiX(pt.y)
    );
}

QColor colorForSnapKind(SnapKind kind)
{
    switch (kind) {
        case SnapKind::Endpoint:
            return QColor(16, 185, 129);  // Emerald
        case SnapKind::Center:
        case SnapKind::ViewCenter:
            return QColor(245, 158, 11);  // Amber
        case SnapKind::Midpoint:
        case SnapKind::Quadrant:
            return QColor(6, 182, 212);  // Cyan
        case SnapKind::Edge:
            return QColor(37, 99, 235);  // Royal Blue
        case SnapKind::ViewBorder:
            return QColor(124, 58, 237);  // Violet
        case SnapKind::SheetAlignment:
            return QColor(6, 182, 212);
        case SnapKind::None:
        default:
            return QColor(16, 185, 129);
    }
}

QPainterPath buildSnapGlyphPath(SnapKind kind)
{
    QPainterPath path;
    const double r = TechDrawGui::Rez::guiX(1.8);
    switch (kind) {
        case SnapKind::Endpoint:
            path.addEllipse(QPointF(0.0, 0.0), r, r);
            break;
        case SnapKind::Center:
        case SnapKind::ViewCenter:
            path.addEllipse(QPointF(0.0, 0.0), r * 0.85, r * 0.85);
            path.moveTo(-r * 1.4, 0.0);
            path.lineTo(r * 1.4, 0.0);
            path.moveTo(0.0, -r * 1.4);
            path.lineTo(0.0, r * 1.4);
            break;
        case SnapKind::Midpoint:
        case SnapKind::Quadrant:
            // Diamond
            path.moveTo(0.0, -r * 1.15);
            path.lineTo(r * 1.15, 0.0);
            path.lineTo(0.0, r * 1.15);
            path.lineTo(-r * 1.15, 0.0);
            path.closeSubpath();
            break;
        case SnapKind::Edge:
        case SnapKind::ViewBorder:
        default:
            // Square
            path.addRect(-r, -r, r * 2.0, r * 2.0);
            break;
    }
    return path;
}

}  // namespace

QString DrawingSnapHelper::labelForKind(SnapKind kind)
{
    switch (kind) {
        case SnapKind::Endpoint:
            return QCoreApplication::translate("DrawingSnap", "Endpoint");
        case SnapKind::Center:
            return QCoreApplication::translate("DrawingSnap", "Center");
        case SnapKind::Midpoint:
            return QCoreApplication::translate("DrawingSnap", "Midpoint");
        case SnapKind::Quadrant:
            return QCoreApplication::translate("DrawingSnap", "Quadrant");
        case SnapKind::Edge:
            return QCoreApplication::translate("DrawingSnap", "Edge");
        case SnapKind::ViewBorder:
            return QCoreApplication::translate("DrawingSnap", "Border");
        case SnapKind::ViewCenter:
            return QCoreApplication::translate("DrawingSnap", "View Center");
        case SnapKind::SheetAlignment:
            return QCoreApplication::translate("DrawingSnap", "Align");
        case SnapKind::None:
        default:
            return {};
    }
}

SnapResult DrawingSnapHelper::snapToViewGeometry(
    TechDraw::DrawViewPart* dvp,
    const QPointF& cursorScenePos,
    double snapRadiusMm,
    bool includeViewBorders
)
{
    SnapResult res;
    res.scenePos = cursorScenePos;

    if (!dvp || (QApplication::keyboardModifiers() & Qt::AltModifier)) {
        return res;
    }

    const QPointF viewCenterScene(
        TechDrawGui::Rez::guiX(dvp->X.getValue()),
        TechDrawGui::Rez::guiX(-dvp->Y.getValue())
    );
    const double radiusScene = TechDrawGui::Rez::guiX(std::max(1.0, snapRadiusMm));

    // Tiered priority search:
    // Priority 1: Endpoints, Arc/Circle Centers, View Center
    // Priority 2: Edge Midpoints & Circle Quadrants
    // Priority 3: Nearest Point on Projected Edge Borders
    // Priority 4: View Bounding-Box Corners & Borders
    double bestP1Dist = radiusScene;
    QPointF bestP1Pt = cursorScenePos;
    SnapKind bestP1Kind = SnapKind::None;

    auto considerP1 = [&](const QPointF& pt, SnapKind kind) {
        const double dist = std::hypot(cursorScenePos.x() - pt.x(), cursorScenePos.y() - pt.y());
        if (dist < bestP1Dist) {
            bestP1Dist = dist;
            bestP1Pt = pt;
            bestP1Kind = kind;
        }
    };

    considerP1(viewCenterScene, SnapKind::ViewCenter);

    for (const auto& vert : dvp->getVertexGeometry()) {
        if (!vert) {
            continue;
        }
        const QPointF pt = viewGeomToScene(viewCenterScene, vert->point());
        considerP1(pt, vert->isCenter() ? SnapKind::Center : SnapKind::Endpoint);
    }

    if (bestP1Kind != SnapKind::None) {
        res.scenePos = bestP1Pt;
        res.kind = bestP1Kind;
        res.label = labelForKind(bestP1Kind);
        res.snapped = true;
        return res;
    }

    // Priority 2 & 3: Scan projected edges for midpoints, circle quadrants, and nearest edge point
    double bestP2Dist = radiusScene;
    QPointF bestP2Pt = cursorScenePos;
    SnapKind bestP2Kind = SnapKind::None;

    double bestP3Dist = radiusScene * 0.85;
    QPointF bestP3Pt = cursorScenePos;
    bool hasP3 = false;

    const Base::Vector3d cursorLocalGeom(
        TechDrawGui::Rez::appX(cursorScenePos.x() - viewCenterScene.x()),
        TechDrawGui::Rez::appX(cursorScenePos.y() - viewCenterScene.y()),
        0.0
    );

    auto considerP2 = [&](const QPointF& pt, SnapKind kind) {
        const double dist = std::hypot(cursorScenePos.x() - pt.x(), cursorScenePos.y() - pt.y());
        if (dist < bestP2Dist) {
            bestP2Dist = dist;
            bestP2Pt = pt;
            bestP2Kind = kind;
        }
    };

    for (const auto& edge : dvp->getEdgeGeometry()) {
        if (!edge || !edge->getHlrVisible()) {
            continue;
        }

        const auto gtype = edge->getGeomType();
        if (gtype == TechDraw::GeomType::CIRCLE) {
            const auto circle = std::static_pointer_cast<TechDraw::Circle>(edge);
            const QPointF centerScene = viewGeomToScene(viewCenterScene, circle->center);
            considerP1(centerScene, SnapKind::Center);

            // 4 cardinal quadrant points (0, 90, 180, 270 deg)
            const double r = circle->radius;
            if (r > 1e-4) {
                considerP2(
                    viewGeomToScene(viewCenterScene, Base::Vector3d(circle->center.x + r, circle->center.y, 0.0)),
                    SnapKind::Quadrant
                );
                considerP2(
                    viewGeomToScene(viewCenterScene, Base::Vector3d(circle->center.x - r, circle->center.y, 0.0)),
                    SnapKind::Quadrant
                );
                considerP2(
                    viewGeomToScene(viewCenterScene, Base::Vector3d(circle->center.x, circle->center.y + r, 0.0)),
                    SnapKind::Quadrant
                );
                considerP2(
                    viewGeomToScene(viewCenterScene, Base::Vector3d(circle->center.x, circle->center.y - r, 0.0)),
                    SnapKind::Quadrant
                );

                // Nearest point on circle circumference
                const double dx = cursorLocalGeom.x - circle->center.x;
                const double dy = cursorLocalGeom.y - circle->center.y;
                const double d = std::hypot(dx, dy);
                if (d > 1e-6) {
                    const Base::Vector3d nearGeom(
                        circle->center.x + (dx / d) * r,
                        circle->center.y + (dy / d) * r,
                        0.0
                    );
                    const QPointF nearScene = viewGeomToScene(viewCenterScene, nearGeom);
                    const double dist = std::hypot(
                        cursorScenePos.x() - nearScene.x(),
                        cursorScenePos.y() - nearScene.y()
                    );
                    if (dist < bestP3Dist) {
                        bestP3Dist = dist;
                        bestP3Pt = nearScene;
                        hasP3 = true;
                    }
                }
            }
            continue;
        }

        // Midpoint of open edges (line segments, circular arcs, splines)
        if (!edge->closed()) {
            try {
                const Base::Vector3d midGeom = edge->getMidPoint();
                considerP2(viewGeomToScene(viewCenterScene, midGeom), SnapKind::Midpoint);
            }
            catch (...) {
            }
        }

        // Nearest point along edge border
        if (gtype == TechDraw::GeomType::GENERIC) {
            try {
                const Base::Vector3d s = edge->getStartPoint();
                const Base::Vector3d e = edge->getEndPoint();
                const double vx = e.x - s.x;
                const double vy = e.y - s.y;
                const double lenSq = vx * vx + vy * vy;
                if (lenSq > 1e-8) {
                    const double t = std::clamp(
                        ((cursorLocalGeom.x - s.x) * vx + (cursorLocalGeom.y - s.y) * vy) / lenSq,
                        0.0,
                        1.0
                    );
                    const Base::Vector3d proj(s.x + t * vx, s.y + t * vy, 0.0);
                    const QPointF projScene = viewGeomToScene(viewCenterScene, proj);
                    const double dist = std::hypot(
                        cursorScenePos.x() - projScene.x(),
                        cursorScenePos.y() - projScene.y()
                    );
                    if (dist < bestP3Dist) {
                        bestP3Dist = dist;
                        bestP3Pt = projScene;
                        hasP3 = true;
                    }
                }
            }
            catch (...) {
            }
        }
        else {
            try {
                const Base::Vector3d nearGeom = edge->nearPoint(cursorLocalGeom);
                const QPointF nearScene = viewGeomToScene(viewCenterScene, nearGeom);
                const double dist = std::hypot(
                    cursorScenePos.x() - nearScene.x(),
                    cursorScenePos.y() - nearScene.y()
                );
                if (dist < bestP3Dist) {
                    bestP3Dist = dist;
                    bestP3Pt = nearScene;
                    hasP3 = true;
                }
            }
            catch (...) {
            }
        }
    }

    if (bestP1Kind != SnapKind::None) {
        res.scenePos = bestP1Pt;
        res.kind = bestP1Kind;
        res.label = labelForKind(bestP1Kind);
        res.snapped = true;
        return res;
    }

    if (bestP2Kind != SnapKind::None) {
        res.scenePos = bestP2Pt;
        res.kind = bestP2Kind;
        res.label = labelForKind(bestP2Kind);
        res.snapped = true;
        return res;
    }

    if (hasP3) {
        res.scenePos = bestP3Pt;
        res.kind = SnapKind::Edge;
        res.label = labelForKind(SnapKind::Edge);
        res.snapped = true;
        return res;
    }

    // Priority 4: View bounding-box corners and borders
    if (includeViewBorders) {
        const double halfW = TechDrawGui::Rez::guiX(dvp->getBoxX() * 0.5);
        const double halfH = TechDrawGui::Rez::guiX(dvp->getBoxY() * 0.5);
        if (halfW > 1.0 && halfH > 1.0) {
            const double left = viewCenterScene.x() - halfW;
            const double right = viewCenterScene.x() + halfW;
            const double top = viewCenterScene.y() - halfH;
            const double bottom = viewCenterScene.y() + halfH;

            // Check 4 corners and 4 border midpoints first
            const QPointF borderPts[] = {
                {left, top},
                {right, top},
                {right, bottom},
                {left, bottom},
                {viewCenterScene.x(), top},
                {viewCenterScene.x(), bottom},
                {left, viewCenterScene.y()},
                {right, viewCenterScene.y()},
            };
            double bestDist = radiusScene;
            QPointF bestPt = cursorScenePos;
            bool snappedBorder = false;
            for (const QPointF& bp : borderPts) {
                const double d = std::hypot(cursorScenePos.x() - bp.x(), cursorScenePos.y() - bp.y());
                if (d < bestDist) {
                    bestDist = d;
                    bestPt = bp;
                    snappedBorder = true;
                }
            }

            // Also snap anywhere along the 4 view border edges when within tolerance
            if (!snappedBorder) {
                const double tol = radiusScene * 0.75;
                if (cursorScenePos.y() >= top - tol && cursorScenePos.y() <= bottom + tol) {
                    if (std::abs(cursorScenePos.x() - left) <= tol) {
                        bestPt = QPointF(left, std::clamp(cursorScenePos.y(), top, bottom));
                        snappedBorder = true;
                    }
                    else if (std::abs(cursorScenePos.x() - right) <= tol) {
                        bestPt = QPointF(right, std::clamp(cursorScenePos.y(), top, bottom));
                        snappedBorder = true;
                    }
                }
                if (!snappedBorder && cursorScenePos.x() >= left - tol && cursorScenePos.x() <= right + tol) {
                    if (std::abs(cursorScenePos.y() - top) <= tol) {
                        bestPt = QPointF(std::clamp(cursorScenePos.x(), left, right), top);
                        snappedBorder = true;
                    }
                    else if (std::abs(cursorScenePos.y() - bottom) <= tol) {
                        bestPt = QPointF(std::clamp(cursorScenePos.x(), left, right), bottom);
                        snappedBorder = true;
                    }
                }
            }

            if (snappedBorder) {
                res.scenePos = bestPt;
                res.kind = SnapKind::ViewBorder;
                res.label = labelForKind(SnapKind::ViewBorder);
                res.snapped = true;
                return res;
            }
        }
    }

    return res;
}

SnapResult DrawingSnapHelper::snapToSheetAndViews(
    TechDraw::DrawPage* page,
    TechDrawGui::QGSPage* scene,
    const QPointF& cursorScenePos,
    double halfWidthScene,
    double halfHeightScene,
    double snapRadiusMm
)
{
    SnapResult res;
    res.scenePos = cursorScenePos;

    if (!page || (QApplication::keyboardModifiers() & Qt::AltModifier)) {
        return res;
    }

    const double tol = TechDrawGui::Rez::guiX(std::max(1.0, snapRadiusMm));
    double pageW = 420.0;
    double pageH = 297.0;
    if (page->Template.getValue()) {
        pageW = page->getPageWidth();
        pageH = page->getPageHeight();
    }

    // Scene coordinates: X in [0, guiX(pageW)], Y in [-guiX(pageH), 0]
    const double sheetLeft = 0.0;
    const double sheetRight = TechDrawGui::Rez::guiX(pageW);
    const double sheetTop = -TechDrawGui::Rez::guiX(pageH);
    const double sheetBottom = 0.0;
    const double margin = TechDrawGui::Rez::guiX(14.0);

    double bestDx = tol;
    double bestDy = tol;

    auto trySnapX = [&](double candidateCenterX, double guideLineX, double y0, double y1) {
        const double dx = std::abs(cursorScenePos.x() - candidateCenterX);
        if (dx < bestDx) {
            bestDx = dx;
            res.scenePos.setX(candidateCenterX);
            res.hasGuideX = true;
            res.guideX = guideLineX;
            res.guideY0 = y0;
            res.guideY1 = y1;
        }
    };

    auto trySnapY = [&](double candidateCenterY, double guideLineY, double x0, double x1) {
        const double dy = std::abs(cursorScenePos.y() - candidateCenterY);
        if (dy < bestDy) {
            bestDy = dy;
            res.scenePos.setY(candidateCenterY);
            res.hasGuideY = true;
            res.guideY = guideLineY;
            res.guideX0 = x0;
            res.guideX1 = x1;
        }
    };

    // Sheet centerlines
    const double sheetMidX = (sheetLeft + sheetRight) * 0.5;
    const double sheetMidY = (sheetTop + sheetBottom) * 0.5;
    trySnapX(sheetMidX, sheetMidX, sheetTop + margin, sheetBottom - margin);
    trySnapY(sheetMidY, sheetMidY, sheetLeft + margin, sheetRight - margin);

    // Sheet border margins (snap view outer borders cleanly inside printable border)
    trySnapX(sheetLeft + margin + halfWidthScene, sheetLeft + margin, sheetTop + margin, sheetBottom - margin);
    trySnapX(sheetRight - margin - halfWidthScene, sheetRight - margin, sheetTop + margin, sheetBottom - margin);
    trySnapY(sheetTop + margin + halfHeightScene, sheetTop + margin, sheetLeft + margin, sheetRight - margin);
    trySnapY(sheetBottom - margin - halfHeightScene, sheetBottom - margin, sheetLeft + margin, sheetRight - margin);

    // Existing views' centers and outer borders
    if (scene) {
        for (TechDrawGui::QGIView* qgiv : scene->getViews()) {
            if (!qgiv) {
                continue;
            }
            auto* dvp = dynamic_cast<TechDraw::DrawViewPart*>(qgiv->getViewObject());
            if (!dvp) {
                continue;
            }
            const QPointF otherCenter(
                TechDrawGui::Rez::guiX(dvp->X.getValue()),
                TechDrawGui::Rez::guiX(-dvp->Y.getValue())
            );
            const double otherHalfW = TechDrawGui::Rez::guiX(dvp->getBoxX() * 0.5);
            const double otherHalfH = TechDrawGui::Rez::guiX(dvp->getBoxY() * 0.5);

            const double spanY0 = std::min(otherCenter.y() - otherHalfH, cursorScenePos.y() - halfHeightScene);
            const double spanY1 = std::max(otherCenter.y() + otherHalfH, cursorScenePos.y() + halfHeightScene);
            const double spanX0 = std::min(otherCenter.x() - otherHalfW, cursorScenePos.x() - halfWidthScene);
            const double spanX1 = std::max(otherCenter.x() + otherHalfW, cursorScenePos.x() + halfWidthScene);

            // Center-to-center alignment
            trySnapX(otherCenter.x(), otherCenter.x(), spanY0, spanY1);
            trySnapY(otherCenter.y(), otherCenter.y(), spanX0, spanX1);

            // Outer border edge-to-edge alignment
            if (otherHalfW > 1.0 && halfWidthScene > 1.0) {
                trySnapX(otherCenter.x() - otherHalfW + halfWidthScene, otherCenter.x() - otherHalfW, spanY0, spanY1);
                trySnapX(otherCenter.x() + otherHalfW - halfWidthScene, otherCenter.x() + otherHalfW, spanY0, spanY1);
            }
            if (otherHalfH > 1.0 && halfHeightScene > 1.0) {
                trySnapY(otherCenter.y() - otherHalfH + halfHeightScene, otherCenter.y() - otherHalfH, spanX0, spanX1);
                trySnapY(otherCenter.y() + otherHalfH - halfHeightScene, otherCenter.y() + otherHalfH, spanX0, spanX1);
            }
        }
    }

    if (res.hasGuideX || res.hasGuideY) {
        res.kind = SnapKind::SheetAlignment;
        res.label = labelForKind(SnapKind::SheetAlignment);
        res.snapped = true;
    }
    return res;
}

SnapIndicatorOverlay::~SnapIndicatorOverlay()
{
    clear();
}

void SnapIndicatorOverlay::attachToScene(TechDrawGui::QGSPage* scene)
{
    clear();
    if (!scene) {
        return;
    }

    m_glyph = new QGraphicsPathItem();
    m_glyph->setZValue(ZVALUE::TRACKER + 4);
    m_glyph->hide();
    scene->addItem(m_glyph);

    m_badge = new QGraphicsSimpleTextItem();
    QFont badgeFont = m_badge->font();
    badgeFont.setPointSizeF(22.0);
    badgeFont.setBold(true);
    m_badge->setFont(badgeFont);
    m_badge->setZValue(ZVALUE::TRACKER + 5);
    m_badge->hide();
    scene->addItem(m_badge);

    QPen guidePen(QColor(6, 182, 212), 1.4, Qt::DashLine);
    guidePen.setCosmetic(true);

    m_guideX = new QGraphicsLineItem();
    m_guideX->setPen(guidePen);
    m_guideX->setZValue(ZVALUE::TRACKER + 1);
    m_guideX->hide();
    scene->addItem(m_guideX);

    m_guideY = new QGraphicsLineItem();
    m_guideY->setPen(guidePen);
    m_guideY->setZValue(ZVALUE::TRACKER + 1);
    m_guideY->hide();
    scene->addItem(m_guideY);
}

void SnapIndicatorOverlay::clear()
{
    auto removeSafe = [](QGraphicsItem* item) {
        if (item) {
            if (item->scene()) {
                item->scene()->removeItem(item);
            }
            delete item;
        }
    };
    removeSafe(m_glyph);
    removeSafe(m_badge);
    removeSafe(m_guideX);
    removeSafe(m_guideY);
    m_glyph = nullptr;
    m_badge = nullptr;
    m_guideX = nullptr;
    m_guideY = nullptr;
}

void SnapIndicatorOverlay::update(const SnapResult& snap)
{
    if (!snap.snapped) {
        hide();
        return;
    }

    const QColor col = colorForSnapKind(snap.kind);

    if (m_glyph) {
        if (snap.kind != SnapKind::SheetAlignment) {
            QPen pen(col, 2.0, Qt::SolidLine);
            pen.setCosmetic(true);
            m_glyph->setPen(pen);
            m_glyph->setBrush(QBrush(QColor(col.red(), col.green(), col.blue(), 42)));
            m_glyph->setPath(buildSnapGlyphPath(snap.kind));
            m_glyph->setPos(snap.scenePos);
            m_glyph->show();
        }
        else {
            m_glyph->hide();
        }
    }

    if (m_badge) {
        if (!snap.label.isEmpty() && snap.kind != SnapKind::SheetAlignment) {
            m_badge->setText(snap.label);
            m_badge->setBrush(QBrush(col.darker(115)));
            m_badge->setPos(
                snap.scenePos.x() + TechDrawGui::Rez::guiX(2.6),
                snap.scenePos.y() - TechDrawGui::Rez::guiX(4.2)
            );
            m_badge->show();
        }
        else {
            m_badge->hide();
        }
    }

    if (m_guideX) {
        if (snap.hasGuideX) {
            m_guideX->setLine(snap.guideX, snap.guideY0, snap.guideX, snap.guideY1);
            m_guideX->show();
        }
        else {
            m_guideX->hide();
        }
    }

    if (m_guideY) {
        if (snap.hasGuideY) {
            m_guideY->setLine(snap.guideX0, snap.guideY, snap.guideX1, snap.guideY);
            m_guideY->show();
        }
        else {
            m_guideY->hide();
        }
    }
}

void SnapIndicatorOverlay::hide()
{
    if (m_glyph) {
        m_glyph->hide();
    }
    if (m_badge) {
        m_badge->hide();
    }
    if (m_guideX) {
        m_guideX->hide();
    }
    if (m_guideY) {
        m_guideY->hide();
    }
}

}  // namespace DrawingGui
