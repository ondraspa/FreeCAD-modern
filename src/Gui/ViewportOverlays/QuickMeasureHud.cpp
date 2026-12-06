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

#include <QApplication>
#include <QClipboard>
#include <QHBoxLayout>
#include <QLabel>
#include <QTimer>
#include <QToolButton>
#include <QVBoxLayout>

#include "QuickMeasureHud.h"

namespace Gui
{

namespace
{

constexpr int kBottomRightInsetXPx = 68;
constexpr int kBottomRightInsetYPx = 10;

void clearLayoutWidgets(QLayout* layout)
{
    if (!layout) {
        return;
    }
    while (QLayoutItem* item = layout->takeAt(0)) {
        if (QWidget* w = item->widget()) {
            w->deleteLater();
        }
        delete item;
    }
}

}  // namespace

QuickMeasureHud::QuickMeasureHud(QWidget* parent)
    : QFrame(parent)
{
    setObjectName(QStringLiteral("QuickMeasureHud"));
    setFrameShape(QFrame::StyledPanel);
    setAttribute(Qt::WA_StyledBackground, true);
    setFocusPolicy(Qt::NoFocus);

    m_rootLayout = new QVBoxLayout(this);
    m_rootLayout->setContentsMargins(6, 4, 6, 4);
    m_rootLayout->setSpacing(3);

    // Expandable details drawer (appears above the pill so bottom edge stays anchored)
    m_detailsWidget = new QWidget(this);
    m_detailsWidget->setObjectName(QStringLiteral("quickMeasureDetails"));
    m_detailsLayout = new QVBoxLayout(m_detailsWidget);
    m_detailsLayout->setContentsMargins(2, 2, 2, 4);
    m_detailsLayout->setSpacing(2);
    m_detailsWidget->hide();
    m_rootLayout->addWidget(m_detailsWidget);

    // Always-visible compact summary row
    m_summaryRow = new QWidget(this);
    auto* rowLayout = new QHBoxLayout(m_summaryRow);
    rowLayout->setContentsMargins(0, 0, 0, 0);
    rowLayout->setSpacing(4);

    auto* iconBadge = new QLabel(QStringLiteral("⌖"), m_summaryRow);
    iconBadge->setObjectName(QStringLiteral("quickMeasureIcon"));
    rowLayout->addWidget(iconBadge);

    auto* chipsHost = new QWidget(m_summaryRow);
    m_chipsLayout = new QHBoxLayout(chipsHost);
    m_chipsLayout->setContentsMargins(0, 0, 0, 0);
    m_chipsLayout->setSpacing(4);
    rowLayout->addWidget(chipsHost);

    m_copiedBadge = new QLabel(tr("Copied"), m_summaryRow);
    m_copiedBadge->setObjectName(QStringLiteral("quickMeasureCopiedBadge"));
    m_copiedBadge->hide();
    rowLayout->addWidget(m_copiedBadge);

    m_expandButton = new QToolButton(m_summaryRow);
    m_expandButton->setObjectName(QStringLiteral("quickMeasureExpandBtn"));
    m_expandButton->setAutoRaise(true);
    m_expandButton->setText(QStringLiteral("▴"));
    m_expandButton->setToolTip(tr("Show ΔX / ΔY / ΔZ measurement details"));
    connect(m_expandButton, &QToolButton::clicked, this, &QuickMeasureHud::onToggleExpanded);
    m_expandButton->hide();
    rowLayout->addWidget(m_expandButton);

    m_rootLayout->addWidget(m_summaryRow);

    m_copiedTimer = new QTimer(this);
    m_copiedTimer->setSingleShot(true);
    m_copiedTimer->setInterval(1200);
    connect(m_copiedTimer, &QTimer::timeout, this, &QuickMeasureHud::onClearCopiedBadge);

    hide();
}

QString QuickMeasureHud::extractCopyValue(const QString& metricToken)
{
    const int colon = metricToken.indexOf(QLatin1Char(':'));
    if (colon >= 0) {
        return metricToken.mid(colon + 1).trimmed();
    }
    return metricToken.trimmed();
}

void QuickMeasureHud::setMeasurement(const QString& summary, const QStringList& details)
{
    const QString cleaned = summary.simplified();
    if (cleaned.isEmpty()) {
        clearMeasurement();
        return;
    }

    m_summary = cleaned;
    m_details = details;
    if (m_details.isEmpty()) {
        m_expanded = false;
    }

    rebuildChips();
    show();
    raise();
    if (m_lastHostRect.isValid()) {
        updateGeometryInRect(m_lastHostRect);
    }
}

void QuickMeasureHud::clearMeasurement()
{
    m_summary.clear();
    m_details.clear();
    m_expanded = false;
    m_detailsWidget->hide();
    m_copiedBadge->hide();
    hide();
}

QString QuickMeasureHud::currentSummary() const
{
    return m_summary;
}

QStringList QuickMeasureHud::currentDetails() const
{
    return m_details;
}

bool QuickMeasureHud::isExpanded() const
{
    return m_expanded;
}

void QuickMeasureHud::setExpanded(bool expanded)
{
    const bool next = expanded && !m_details.isEmpty();
    if (m_expanded == next) {
        return;
    }
    m_expanded = next;
    m_detailsWidget->setVisible(m_expanded);
    m_expandButton->setText(m_expanded ? QStringLiteral("▾") : QStringLiteral("▴"));
    adjustSize();
    if (m_lastHostRect.isValid()) {
        updateGeometryInRect(m_lastHostRect);
    }
}

void QuickMeasureHud::onToggleExpanded()
{
    setExpanded(!m_expanded);
}

void QuickMeasureHud::onClearCopiedBadge()
{
    m_copiedBadge->hide();
    adjustSize();
    if (m_lastHostRect.isValid()) {
        updateGeometryInRect(m_lastHostRect);
    }
}

void QuickMeasureHud::copyMetricText(const QString& metricToken)
{
    const QString val = extractCopyValue(metricToken);
    if (val.isEmpty()) {
        return;
    }
    if (QClipboard* cb = QApplication::clipboard()) {
        cb->setText(val);
    }
    m_copiedBadge->show();
    m_copiedTimer->start();
    adjustSize();
    if (m_lastHostRect.isValid()) {
        updateGeometryInRect(m_lastHostRect);
    }
    Q_EMIT valueCopied(val);
}

void QuickMeasureHud::rebuildChips()
{
    clearLayoutWidgets(m_chipsLayout);
    clearLayoutWidgets(m_detailsLayout);

    // Split comma-separated summary metrics into individual clickable copy chips
    const QStringList tokens = m_summary.split(QStringLiteral(", "), Qt::SkipEmptyParts);
    for (const QString& tok : tokens) {
        auto* chip = new QToolButton(m_summaryRow);
        chip->setObjectName(QStringLiteral("quickMeasureChip"));
        chip->setAutoRaise(true);
        chip->setFocusPolicy(Qt::NoFocus);
        chip->setText(tok.trimmed());
        chip->setToolTip(tr("Click to copy %1").arg(extractCopyValue(tok)));
        connect(chip, &QToolButton::clicked, this, [this, tok]() { copyMetricText(tok); });
        m_chipsLayout->addWidget(chip);
    }

    const bool hasDetails = !m_details.isEmpty();
    m_expandButton->setVisible(hasDetails);
    m_expandButton->setText(m_expanded ? QStringLiteral("▾") : QStringLiteral("▴"));

    if (hasDetails) {
        auto* deltaRow = new QWidget(m_detailsWidget);
        auto* deltaLayout = new QHBoxLayout(deltaRow);
        deltaLayout->setContentsMargins(0, 0, 0, 0);
        deltaLayout->setSpacing(4);
        for (const QString& detail : m_details) {
            auto* dChip = new QToolButton(deltaRow);
            dChip->setObjectName(QStringLiteral("quickMeasureDetailChip"));
            dChip->setAutoRaise(true);
            dChip->setFocusPolicy(Qt::NoFocus);
            dChip->setText(detail.trimmed());
            dChip->setToolTip(tr("Click to copy %1").arg(extractCopyValue(detail)));
            connect(dChip, &QToolButton::clicked, this, [this, detail]() { copyMetricText(detail); });
            deltaLayout->addWidget(dChip);
        }
        auto* openMeasureBtn = new QToolButton(deltaRow);
        openMeasureBtn->setObjectName(QStringLiteral("quickMeasureOpenBtn"));
        openMeasureBtn->setAutoRaise(true);
        openMeasureBtn->setFocusPolicy(Qt::NoFocus);
        openMeasureBtn->setText(tr("Measure…"));
        connect(openMeasureBtn, &QToolButton::clicked, this, &QuickMeasureHud::openMeasureRequested);
        deltaLayout->addWidget(openMeasureBtn);

        auto* openMassBtn = new QToolButton(deltaRow);
        openMassBtn->setObjectName(QStringLiteral("quickMeasureMassBtn"));
        openMassBtn->setAutoRaise(true);
        openMassBtn->setFocusPolicy(Qt::NoFocus);
        openMassBtn->setText(tr("Mass…"));
        openMassBtn->setToolTip(tr("Open Mass Properties (Volume, Mass, Center of Mass, Inertia)"));
        connect(openMassBtn, &QToolButton::clicked, this, &QuickMeasureHud::openMassPropertiesRequested);
        deltaLayout->addWidget(openMassBtn);

        m_detailsLayout->addWidget(deltaRow);
    }

    m_detailsWidget->setVisible(m_expanded && hasDetails);
    adjustSize();
}

void QuickMeasureHud::updateGeometryInRect(const QRect& hostRect)
{
    m_lastHostRect = hostRect;
    if (!hostRect.isValid()) {
        return;
    }

    adjustSize();
    const QSize sz = sizeHint();
    const int x = std::max(hostRect.left() + 8, hostRect.right() - sz.width() - kBottomRightInsetXPx);
    const int y = std::max(hostRect.top() + 8, hostRect.bottom() - sz.height() - kBottomRightInsetYPx);
    setGeometry(QRect(QPoint(x, y), sz));
    raise();
}

}  // namespace Gui
