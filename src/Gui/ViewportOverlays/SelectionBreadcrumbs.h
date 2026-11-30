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

#include <QFrame>
#include <QIcon>
#include <QPoint>
#include <QRect>
#include <QString>

#include <FCGlobal.h>

class QHBoxLayout;

namespace Gui
{

struct GuiExport BreadcrumbNode
{
    QString label;
    QIcon icon;
    std::string documentName;
    std::string objectName;
    std::string subElement;
    bool isSelected {false};
};

/**
 * SolidWorks-inspired Selection Breadcrumbs overlay.
 * Appears at the top-left of the active 3D viewport only when geometry/objects are selected,
 * letting the user jump directly to any parent container, feature, sketch, or sub-element.
 * Can also be summoned near the cursor with the 'D' key.
 */
class GuiExport SelectionBreadcrumbs: public QFrame
{
    Q_OBJECT

public:
    explicit SelectionBreadcrumbs(QWidget* parent = nullptr);
    ~SelectionBreadcrumbs() override = default;

    void setBreadcrumbs(const std::vector<BreadcrumbNode>& nodes);
    void clear();

    const std::vector<BreadcrumbNode>& nodes() const;
    int nodeCount() const;

    void updateGeometryInRect(const QRect& viewportRect);
    void moveNearPointInRect(const QPoint& localPos, const QRect& viewportRect);
    void resetPinnedPosition();
    bool isPinnedNearCursor() const;

Q_SIGNALS:
    void nodeClicked(
        const std::string& documentName,
        const std::string& objectName,
        const std::string& subElement
    );

private:
    void clearLayout();

    QHBoxLayout* m_layout {nullptr};
    std::vector<BreadcrumbNode> m_nodes;
    bool m_pinnedNearCursor {false};
    QPoint m_pinnedLocalPos;
};

}  // namespace Gui
