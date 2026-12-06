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

#include <FCGlobal.h>

class QLabel;
class QToolButton;

namespace Gui
{

/**
 * Floating 3D Selection Filter bar (toggled with Alt+F or Heads-Up button).
 * Filters 3D viewport selection to All, Faces (X), Edges (E), Vertices (V), or Bodies (B)
 * via a clean SelectionGate that automatically suspends during active TaskDialogs or Sketcher edit.
 */
class GuiExport SelectionFilterBar: public QFrame
{
    Q_OBJECT

public:
    enum class FilterMode
    {
        All,
        Faces,
        Edges,
        Vertices,
        Bodies,
    };

    explicit SelectionFilterBar(QWidget* parent = nullptr);
    ~SelectionFilterBar() override;

    FilterMode activeFilter() const;
    void setFilterMode(FilterMode mode);
    void toggleFilterMode(FilterMode mode);
    void clearFilter();

    /// Temporarily suspends/restores the SelectionGate when a TaskDialog or Sketcher edit opens.
    void setSuspended(bool suspended);
    bool isSuspended() const;

    bool hasActiveGate() const;

    void updateGeometryInRect(const QRect& hostRect);

    /// Pure predicate helper for unit testing and SelectionGate delegation.
    static bool matchesSubElement(FilterMode mode, const char* typeName, const char* subName);

Q_SIGNALS:
    void filterModeChanged(Gui::SelectionFilterBar::FilterMode mode);
    void closeRequested();

private:
    void setupUi();
    void syncButtons();
    void applySelectionGate();
    void removeSelectionGate();

    FilterMode m_mode {FilterMode::All};
    bool m_suspended {false};
    bool m_gateInstalled {false};

    QToolButton* m_btnAll {nullptr};
    QToolButton* m_btnFaces {nullptr};
    QToolButton* m_btnEdges {nullptr};
    QToolButton* m_btnVertices {nullptr};
    QToolButton* m_btnBodies {nullptr};
    QToolButton* m_btnClose {nullptr};
    QLabel* m_badge {nullptr};
};

}  // namespace Gui
