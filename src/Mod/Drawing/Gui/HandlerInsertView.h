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

#include <QGraphicsRectItem>
#include <QGraphicsSimpleTextItem>

#include <Base/Vector3D.h>
#include <Mod/Drawing/App/ProjectionMath.h>
#include <Mod/Drawing/DrawingGlobal.h>
#include <Mod/TechDraw/Gui/TechDrawHandler.h>

#include "DrawingSnapHelper.h"

namespace App
{
class Document;
class DocumentObject;
}  // namespace App

namespace DrawingGui
{

class TaskInsertViewOptions;

/**
 * Tool-first Model View placement handler with live left PropertyManager options and
 * sheet/view alignment snapping.
 *
 * Shows a live dashed bounding-box ghost preview following the cursor; left-click places
 * a standalone TechDraw::DrawViewPart with the configured orientation, scale, hidden/tangent
 * edge display, and optionally transitions directly into HandlerProjectedView.
 */
class DrawingGuiExport HandlerInsertView: public TechDrawGui::TechDrawHandler
{
public:
    HandlerInsertView(
        App::DocumentObject* source,
        Drawing::StandardOrientation orientation = Drawing::StandardOrientation::Front,
        bool autoStartProjected = true,
        bool enableCentermarks = true
    );
    ~HandlerInsertView() override;

    void setCustomDirection(
        const Base::Vector3d& viewDir,
        const Base::Vector3d& xDir,
        const std::string& label = "Current 3D"
    );

    void setOrientation(Drawing::StandardOrientation orientation);
    void setUseSheetScale(bool useSheet);
    void setCustomScale(double scale);
    void setShowHiddenLines(bool show);
    void setShowTangentEdges(bool show);
    void setAutoStartProjected(bool enabled);
    void setEnableCentermarks(bool enabled);

    void activated() override;
    void deactivated() override;

    void mouseMoveEvent(QMouseEvent* event) override;
    void mouseReleaseEvent(QMouseEvent* event) override;
    void keyPressEvent(QKeyEvent* event) override;

private:
    void computePreviewSizeScene();
    void updatePreviewAt(const QPointF& scenePos);
    void clearPreview();
    void cycleOrientation();
    void openPropertyManager();
    void closePropertyManager();

    App::DocumentObject* m_source {nullptr};
    App::Document* m_ownerDoc {nullptr};
    Drawing::StandardOrientation m_orientation {Drawing::StandardOrientation::Front};
    bool m_useCustomDirection {false};
    Base::Vector3d m_customDir {1.0, -1.0, 1.0};
    Base::Vector3d m_customXDir {1.0, 1.0, 0.0};
    std::string m_customLabel {"Current 3D"};

    bool m_useSheetScale {true};
    double m_customScale {1.0};
    bool m_showHiddenLines {false};
    bool m_showTangentEdges {true};
    bool m_autoStartProjected {true};
    bool m_enableCentermarks {true};

    double m_previewWidthScene {400.0};
    double m_previewHeightScene {300.0};
    QPointF m_lastScenePos;
    QPointF m_snappedScenePos;

    QGraphicsRectItem* m_ghostRect {nullptr};
    QGraphicsSimpleTextItem* m_ghostLabel {nullptr};
    SnapIndicatorOverlay m_snapOverlay;
    TaskInsertViewOptions* m_taskDialog {nullptr};
};

}  // namespace DrawingGui
