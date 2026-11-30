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

#include <QIcon>
#include <QPoint>
#include <QString>
#include <QWidget>

#include <FCGlobal.h>

namespace Gui
{

struct GuiExport MouseGestureSlot
{
    std::string commandName;
    QString label;
    QIcon icon;
};

/**
 * SolidWorks-inspired translucent radial Mouse Gesture wheel triggered by right-button drag.
 *
 * Displays 4 (N/E/S/W) or 8 (N/NE/E/SE/S/SW/W/NW) context-sensitive commands around the
 * initial right-click anchor and executes the highlighted sector command upon button release.
 */
class GuiExport MouseGestureWheel: public QWidget
{
    Q_OBJECT

public:
    static constexpr int kDefaultDeadZonePx = 22;

    explicit MouseGestureWheel(QWidget* parent = nullptr);
    ~MouseGestureWheel() override = default;

    /// Resolve default command names for a shortcut context ("Part", "Sketch", "Assembly", "Drawing").
    static std::vector<std::string> defaultCommandsForContext(
        const std::string& contextId,
        int sectorCount = 4
    );

    /// Compute the active sector index (clockwise from North = 0), or -1 inside the dead-zone.
    static int sectorIndexForDelta(
        const QPoint& deltaFromCenter,
        int sectorCount,
        int deadZonePx = kDefaultDeadZonePx
    );

    /// Show the wheel centered at globalCenter with the given context command names.
    void beginGesture(
        const QPoint& globalCenter,
        const std::vector<std::string>& commandNames
    );

    /// Update hovered sector from current global cursor position.
    void updateCursor(const QPoint& globalPos);

    /// Finish gesture, hide wheel, and return the selected command name (or empty if cancelled).
    std::string finishGesture(const QPoint& globalPos);

    /// Cancel and hide wheel without triggering a command.
    void cancelGesture();

    bool isGestureActive() const { return m_active; }
    int activeSector() const { return m_activeSector; }
    int sectorCount() const { return static_cast<int>(m_slots.size()); }

protected:
    void paintEvent(QPaintEvent* event) override;

private:
    static QString cleanCommandLabel(const QString& raw);

    bool m_active {false};
    QPoint m_anchorGlobal;
    QPoint m_cursorDelta;
    int m_activeSector {-1};
    std::vector<MouseGestureSlot> m_slots;
};

}  // namespace Gui
