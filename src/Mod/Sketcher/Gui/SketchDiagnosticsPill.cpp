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
#include <QStringList>
#include <QToolButton>

#include "SketchDiagnosticsPill.h"

namespace SketcherGui
{

SketchDiagnosticsPill::SketchDiagnosticsPill(QWidget* parent)
    : QFrame(parent)
{
    setObjectName(QStringLiteral("SketchDiagnosticsPill"));
    setFrameShape(QFrame::StyledPanel);
    setAttribute(Qt::WA_StyledBackground, true);
    setFocusPolicy(Qt::NoFocus);
    setupUi();
    hide();
}

void SketchDiagnosticsPill::setupUi()
{
    setStyleSheet(QStringLiteral(
        "QFrame#SketchDiagnosticsPill {"
        "  background-color: rgba(248, 250, 253, 234);"
        "  border: 1px solid rgba(148, 163, 184, 195);"
        "  border-radius: 10px;"
        "}"
        "QFrame#SketchDiagnosticsPill QLabel {"
        "  color: #1e293b;"
        "  font-size: 11px;"
        "  font-weight: 600;"
        "  background: transparent;"
        "}"
        "QFrame#SketchDiagnosticsPill QToolButton {"
        "  background-color: rgba(255, 255, 255, 225);"
        "  color: #0f172a;"
        "  border: 1px solid rgba(148, 163, 184, 160);"
        "  border-radius: 6px;"
        "  padding: 2px 8px;"
        "  font-size: 11px;"
        "  font-weight: 600;"
        "}"
        "QFrame#SketchDiagnosticsPill QToolButton:hover {"
        "  background-color: rgba(219, 234, 254, 240);"
        "  border-color: #3b82f6;"
        "}"
        "QFrame#SketchDiagnosticsPill QToolButton#sketchDiagFixBtn {"
        "  background-color: #2563eb;"
        "  color: #ffffff;"
        "  border-color: #1d4ed8;"
        "}"
        "QFrame#SketchDiagnosticsPill QToolButton#sketchDiagFixBtn:hover {"
        "  background-color: #1d4ed8;"
        "}"
        "QFrame#SketchDiagnosticsPill QToolButton#sketchDiagCloseBtn {"
        "  background: transparent;"
        "  border: none;"
        "  color: #64748b;"
        "  padding: 2px 4px;"
        "}"
        "QFrame#SketchDiagnosticsPill QToolButton#sketchDiagCloseBtn:hover {"
        "  color: #0f172a;"
        "}"
    ));

    auto* layout = new QHBoxLayout(this);
    layout->setContentsMargins(10, 4, 8, 4);
    layout->setSpacing(6);

    m_statusLabel = new QLabel(this);
    m_statusLabel->setObjectName(QStringLiteral("sketchDiagStatusLabel"));
    layout->addWidget(m_statusLabel);

    m_zoomBtn = new QToolButton(this);
    m_zoomBtn->setObjectName(QStringLiteral("sketchDiagZoomBtn"));
    m_zoomBtn->setText(tr("Zoom"));
    m_zoomBtn->setToolTip(tr("Cycle and zoom camera onto open endpoints or T-junctions"));
    m_zoomBtn->setFocusPolicy(Qt::NoFocus);
    connect(m_zoomBtn, &QToolButton::clicked, this, &SketchDiagnosticsPill::zoomNextRequested);
    layout->addWidget(m_zoomBtn);

    m_fixBtn = new QToolButton(this);
    m_fixBtn->setObjectName(QStringLiteral("sketchDiagFixBtn"));
    m_fixBtn->setText(tr("Fix Gaps"));
    m_fixBtn->setToolTip(tr("Merge close open endpoints with Coincident constraints (undoable)"));
    m_fixBtn->setFocusPolicy(Qt::NoFocus);
    connect(m_fixBtn, &QToolButton::clicked, this, &SketchDiagnosticsPill::fixGapsRequested);
    layout->addWidget(m_fixBtn);

    m_closeBtn = new QToolButton(this);
    m_closeBtn->setObjectName(QStringLiteral("sketchDiagCloseBtn"));
    m_closeBtn->setText(QStringLiteral("✕"));
    m_closeBtn->setToolTip(tr("Dismiss diagnostic banner for this sketch edit session"));
    m_closeBtn->setFocusPolicy(Qt::NoFocus);
    connect(m_closeBtn, &QToolButton::clicked, this, [this]() {
        m_dismissed = true;
        hide();
    });
    layout->addWidget(m_closeBtn);
}

void SketchDiagnosticsPill::setDiagnostics(
    int openEndpointCount,
    int tJunctionCount,
    int fixableGapCount
)
{
    m_openCount = openEndpointCount;
    m_tJuncCount = tJunctionCount;
    m_fixableCount = fixableGapCount;

    if (m_dismissed || (openEndpointCount <= 0 && tJunctionCount <= 0)) {
        hide();
        return;
    }

    QStringList parts;
    if (openEndpointCount > 0) {
        parts << QStringLiteral("<span style='color:#d97706;'>●</span> %1")
                     .arg(tr("%n open endpoint(s)", "", openEndpointCount));
    }
    if (tJunctionCount > 0) {
        parts << QStringLiteral("<span style='color:#dc2626;'>▲</span> %1")
                     .arg(tr("%n T-junction(s)", "", tJunctionCount));
    }
    m_statusLabel->setText(parts.join(QStringLiteral(" · ")));
    m_fixBtn->setVisible(fixableGapCount > 0);
    if (fixableGapCount > 0) {
        m_fixBtn->setText(tr("Fix %1").arg(fixableGapCount));
    }

    adjustSize();
    show();
    updateGeometryInParent();
    raise();
}

void SketchDiagnosticsPill::updateGeometryInParent()
{
    if (!parentWidget() || isHidden()) {
        return;
    }
    adjustSize();
    const QRect pr = parentWidget()->rect();
    const QSize sz = sizeHint();
    const int x = std::max(12, pr.left() + 14);
    const int y = std::max(12, pr.bottom() - sz.height() - 16);
    setGeometry(QRect(QPoint(x, y), sz));
    raise();
}

}  // namespace SketcherGui
