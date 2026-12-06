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

#include <QFrame>
#include <QRect>
#include <QString>
#include <QStringList>

#include <FCGlobal.h>

class QHBoxLayout;
class QLabel;
class QTimer;
class QToolButton;
class QVBoxLayout;

namespace Gui
{

/**
 * Onshape-style bottom-right floating Live Measure Pill.
 *
 * Displays real-time selection measurements (Length, Diameter, Area, Min/Center Distance,
 * Angle) with click-to-copy numeric chips and an expandable ΔX/ΔY/ΔZ breakdown drawer.
 */
class GuiExport QuickMeasureHud: public QFrame
{
    Q_OBJECT

public:
    explicit QuickMeasureHud(QWidget* parent = nullptr);
    ~QuickMeasureHud() override = default;

    /// Update the live measurement pill. Empty summary hides the HUD cleanly.
    void setMeasurement(const QString& summary, const QStringList& details = {});

    /// Clear and hide the HUD.
    void clearMeasurement();

    /// Position in bottom-right of hostRect with safe padding.
    void updateGeometryInRect(const QRect& hostRect);

    QString currentSummary() const;
    QStringList currentDetails() const;
    bool isExpanded() const;
    void setExpanded(bool expanded);

    /// Extract clean copyable value text from a "Label: 12.50 mm" token.
    static QString extractCopyValue(const QString& metricToken);

Q_SIGNALS:
    void valueCopied(const QString& value);
    void openMeasureRequested();
    void openMassPropertiesRequested();

private Q_SLOTS:
    void onToggleExpanded();
    void onClearCopiedBadge();

private:
    void rebuildChips();
    void copyMetricText(const QString& metricToken);

    QVBoxLayout* m_rootLayout {nullptr};
    QWidget* m_detailsWidget {nullptr};
    QVBoxLayout* m_detailsLayout {nullptr};
    QWidget* m_summaryRow {nullptr};
    QHBoxLayout* m_chipsLayout {nullptr};
    QToolButton* m_expandButton {nullptr};
    QLabel* m_copiedBadge {nullptr};
    QTimer* m_copiedTimer {nullptr};

    QString m_summary;
    QStringList m_details;
    bool m_expanded {false};
    QRect m_lastHostRect;
};

}  // namespace Gui
