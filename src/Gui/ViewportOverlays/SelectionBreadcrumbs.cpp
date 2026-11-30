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

#include <QHBoxLayout>
#include <QLabel>
#include <QStyle>
#include <QToolButton>

#include "SelectionBreadcrumbs.h"

namespace Gui
{

namespace
{

constexpr int kTopLeftMarginPx = 12;

}  // namespace

SelectionBreadcrumbs::SelectionBreadcrumbs(QWidget* parent)
    : QFrame(parent)
{
    setObjectName(QStringLiteral("SelectionBreadcrumbs"));
    setFrameShape(QFrame::StyledPanel);
    setAttribute(Qt::WA_StyledBackground, true);
    setFocusPolicy(Qt::NoFocus);

    m_layout = new QHBoxLayout(this);
    m_layout->setContentsMargins(6, 3, 6, 3);
    m_layout->setSpacing(2);

    hide();
}

void SelectionBreadcrumbs::clearLayout()
{
    if (!m_layout) {
        return;
    }
    while (QLayoutItem* item = m_layout->takeAt(0)) {
        if (QWidget* w = item->widget()) {
            delete w;
        }
        delete item;
    }
}

void SelectionBreadcrumbs::setBreadcrumbs(const std::vector<BreadcrumbNode>& nodes)
{
    clearLayout();
    m_nodes = nodes;
    m_pinnedNearCursor = false;

    if (m_nodes.empty()) {
        hide();
        return;
    }

    for (std::size_t i = 0; i < m_nodes.size(); ++i) {
        if (i > 0) {
            auto* chevron = new QLabel(QStringLiteral("›"), this);
            chevron->setObjectName(QStringLiteral("breadcrumbChevron"));
            chevron->setAlignment(Qt::AlignCenter);
            m_layout->addWidget(chevron);
        }

        const BreadcrumbNode& node = m_nodes[i];
        auto* btn = new QToolButton(this);
        btn->setObjectName(QStringLiteral("breadcrumbNode"));
        btn->setProperty("activeNode", node.isSelected);
        btn->setAutoRaise(true);
        btn->setFocusPolicy(Qt::NoFocus);
        btn->setCursor(Qt::PointingHandCursor);
        btn->setToolButtonStyle(
            node.icon.isNull() ? Qt::ToolButtonTextOnly : Qt::ToolButtonTextBesideIcon
        );
        btn->setIconSize(QSize(15, 15));
        if (!node.icon.isNull()) {
            btn->setIcon(node.icon);
        }
        btn->setText(node.label);
        btn->setToolTip(
            node.subElement.empty()
                ? tr("Select %1").arg(node.label)
                : tr("Selected element %1").arg(node.label)
        );

        const std::string docName = node.documentName;
        const std::string objName = node.objectName;
        const std::string subName = node.subElement;
        connect(btn, &QToolButton::clicked, this, [this, docName, objName, subName]() {
            Q_EMIT nodeClicked(docName, objName, subName);
        });

        btn->style()->unpolish(btn);
        btn->style()->polish(btn);
        m_layout->addWidget(btn);
    }

    adjustSize();
    show();
    raise();
}

void SelectionBreadcrumbs::clear()
{
    clearLayout();
    m_nodes.clear();
    m_pinnedNearCursor = false;
    hide();
}

const std::vector<BreadcrumbNode>& SelectionBreadcrumbs::nodes() const
{
    return m_nodes;
}

int SelectionBreadcrumbs::nodeCount() const
{
    return static_cast<int>(m_nodes.size());
}

void SelectionBreadcrumbs::updateGeometryInRect(const QRect& viewportRect)
{
    if (isHidden() || viewportRect.isEmpty()) {
        return;
    }

    adjustSize();
    const QSize sz = sizeHint();

    int x = viewportRect.left() + kTopLeftMarginPx;
    int y = viewportRect.top() + kTopLeftMarginPx;

    if (m_pinnedNearCursor) {
        x = m_pinnedLocalPos.x() + 14;
        y = m_pinnedLocalPos.y() - sz.height() - 10;
    }

    const int maxX = std::max(viewportRect.left() + 8, viewportRect.right() - sz.width() - 8);
    const int maxY = std::max(viewportRect.top() + 8, viewportRect.bottom() - sz.height() - 8);
    x = std::clamp(x, viewportRect.left() + 8, maxX);
    y = std::clamp(y, viewportRect.top() + 8, maxY);

    setGeometry(QRect(QPoint(x, y), sz));
    raise();
}

void SelectionBreadcrumbs::moveNearPointInRect(const QPoint& localPos, const QRect& viewportRect)
{
    if (m_nodes.empty() || viewportRect.isEmpty()) {
        return;
    }
    m_pinnedNearCursor = true;
    m_pinnedLocalPos = localPos;
    show();
    updateGeometryInRect(viewportRect);
}

void SelectionBreadcrumbs::resetPinnedPosition()
{
    m_pinnedNearCursor = false;
}

bool SelectionBreadcrumbs::isPinnedNearCursor() const
{
    return m_pinnedNearCursor;
}

}  // namespace Gui
