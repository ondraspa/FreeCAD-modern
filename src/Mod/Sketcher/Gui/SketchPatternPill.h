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
#include <QPoint>

#include <Mod/Sketcher/SketcherGlobal.h>

class QDoubleSpinBox;
class QLabel;
class QSpinBox;
class QToolButton;

namespace SketcherGui
{

/**
 * Light translucent floating control pill for interactive Sketch Linear & Circular Patterns.
 * Matches the modern frosted translucent style of floating dimension editors and LiveSectionOverlay,
 * providing live parameter editing (Count, Spacing/Angle, Flip, Equal Spacing, Auto-Constrain)
 * with instant Coin3D ghost preview updates directly on the sketch canvas.
 */
class SketcherGuiExport SketchPatternPill: public QFrame
{
    Q_OBJECT

public:
    enum class Mode
    {
        Linear,
        Circular,
    };

    explicit SketchPatternPill(Mode mode, QWidget* parent = nullptr);
    ~SketchPatternPill() override = default;

    Mode mode() const { return m_mode; }

    int count() const;
    double spacingMm() const;
    double angleDeg() const;
    bool isFlipped() const;
    bool isEqualSpacing() const;
    bool isAutoConstrain() const;

    void setCount(int n);
    void setSpacingMm(double mm);
    void setAngleDeg(double deg);
    void setCenterHint(double cx, double cy);
    void updateGeometryInParent();

Q_SIGNALS:
    void parametersChanged();
    void applyRequested();
    void cancelRequested();

protected:
    void mousePressEvent(QMouseEvent* event) override;
    void mouseMoveEvent(QMouseEvent* event) override;
    void mouseReleaseEvent(QMouseEvent* event) override;
    void keyPressEvent(QKeyEvent* event) override;

private:
    void setupUi();

    Mode m_mode;
    bool m_dragging {false};
    bool m_userMoved {false};
    QPoint m_dragOffset;

    QSpinBox* m_countSpin {nullptr};
    QDoubleSpinBox* m_spacingSpin {nullptr};
    QDoubleSpinBox* m_angleSpin {nullptr};
    QToolButton* m_flipBtn {nullptr};
    QToolButton* m_equalBtn {nullptr};
    QToolButton* m_constrainBtn {nullptr};
    QToolButton* m_applyBtn {nullptr};
    QToolButton* m_cancelBtn {nullptr};
    QLabel* m_centerLabel {nullptr};
};

}  // namespace SketcherGui
