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

#include <Mod/Sketcher/SketcherGlobal.h>

class QLabel;
class QToolButton;

namespace SketcherGui
{

/**
 * Light translucent floating pill displayed during sketch editing whenever dangling
 * open endpoints or 3+-way T-junctions are detected (and the user is not mid-stroke drawing).
 * Provides 1-click Zoom-to-defect cycling and 1-click undoable Auto-Fix for closeable gaps.
 */
class SketcherGuiExport SketchDiagnosticsPill: public QFrame
{
    Q_OBJECT

public:
    explicit SketchDiagnosticsPill(QWidget* parent = nullptr);
    ~SketchDiagnosticsPill() override = default;

    void setDiagnostics(int openEndpointCount, int tJunctionCount, int fixableGapCount);
    void updateGeometryInParent();

    int openEndpointCount() const { return m_openCount; }
    int tJunctionCount() const { return m_tJuncCount; }
    int fixableGapCount() const { return m_fixableCount; }

    void resetDismissed() { m_dismissed = false; }
    bool isDismissed() const { return m_dismissed; }

Q_SIGNALS:
    void zoomNextRequested();
    void fixGapsRequested();

private:
    void setupUi();

    QLabel* m_statusLabel {nullptr};
    QToolButton* m_zoomBtn {nullptr};
    QToolButton* m_fixBtn {nullptr};
    QToolButton* m_closeBtn {nullptr};

    int m_openCount {0};
    int m_tJuncCount {0};
    int m_fixableCount {0};
    bool m_dismissed {false};
};

}  // namespace SketcherGui
