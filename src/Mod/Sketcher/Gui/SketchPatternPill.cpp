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

#include <QDoubleSpinBox>
#include <QHBoxLayout>
#include <QKeyEvent>
#include <QLabel>
#include <QMouseEvent>
#include <QSpinBox>
#include <QToolButton>
#include <QVBoxLayout>

#include "SketchPatternPill.h"

namespace SketcherGui
{

SketchPatternPill::SketchPatternPill(Mode mode, QWidget* parent)
    : QFrame(parent)
    , m_mode(mode)
{
    setObjectName(
        mode == Mode::Linear ? QStringLiteral("SketchLinearPatternPill")
                             : QStringLiteral("SketchCircularPatternPill")
    );
    setFrameShape(QFrame::StyledPanel);
    setAttribute(Qt::WA_StyledBackground, true);
    setupUi();
}

void SketchPatternPill::setupUi()
{
    setStyleSheet(QStringLiteral(
        "QFrame#SketchLinearPatternPill, QFrame#SketchCircularPatternPill {"
        "  background-color: rgba(248, 250, 253, 236);"
        "  border: 1px solid rgba(148, 163, 184, 195);"
        "  border-radius: 10px;"
        "}"
        "QFrame QLabel {"
        "  color: #1e293b;"
        "  font-size: 11px;"
        "  font-weight: 600;"
        "  background: transparent;"
        "}"
        "QFrame QSpinBox, QFrame QDoubleSpinBox {"
        "  background-color: rgba(255, 255, 255, 240);"
        "  color: #0f172a;"
        "  border: 1px solid rgba(148, 163, 184, 180);"
        "  border-radius: 5px;"
        "  padding: 1px 4px;"
        "  font-size: 11px;"
        "}"
        "QFrame QToolButton {"
        "  background-color: rgba(255, 255, 255, 225);"
        "  color: #1e293b;"
        "  border: 1px solid rgba(148, 163, 184, 170);"
        "  border-radius: 6px;"
        "  padding: 2px 7px;"
        "  font-size: 11px;"
        "  font-weight: 600;"
        "}"
        "QFrame QToolButton:hover {"
        "  background-color: rgba(219, 234, 254, 240);"
        "  border-color: #3b82f6;"
        "}"
        "QFrame QToolButton:checked {"
        "  background-color: #2563eb;"
        "  color: #ffffff;"
        "  border-color: #1d4ed8;"
        "}"
        "QFrame QToolButton#patternApplyBtn {"
        "  background-color: #16a34a;"
        "  color: #ffffff;"
        "  border-color: #15803d;"
        "  padding: 2px 9px;"
        "}"
        "QFrame QToolButton#patternApplyBtn:hover {"
        "  background-color: #15803d;"
        "}"
        "QFrame QToolButton#patternCancelBtn {"
        "  background-color: rgba(255, 255, 255, 225);"
        "  color: #dc2626;"
        "  border-color: rgba(220, 38, 38, 120);"
        "  padding: 2px 7px;"
        "}"
    ));

    auto* outer = new QVBoxLayout(this);
    outer->setContentsMargins(10, 6, 10, 6);
    outer->setSpacing(4);

    auto* row1 = new QHBoxLayout();
    row1->setSpacing(6);

    auto* title = new QLabel(
        m_mode == Mode::Linear ? tr("Linear Pattern") : tr("Circular Pattern"),
        this
    );
    row1->addWidget(title);

    auto* countLbl = new QLabel(tr("Count"), this);
    row1->addWidget(countLbl);

    m_countSpin = new QSpinBox(this);
    m_countSpin->setObjectName(QStringLiteral("patternCountSpin"));
    m_countSpin->setRange(2, 64);
    m_countSpin->setValue(m_mode == Mode::Linear ? 3 : 4);
    m_countSpin->setFixedWidth(52);
    connect(m_countSpin, qOverload<int>(&QSpinBox::valueChanged), this, [this](int) {
        Q_EMIT parametersChanged();
    });
    row1->addWidget(m_countSpin);

    if (m_mode == Mode::Linear) {
        auto* spLbl = new QLabel(tr("Spacing"), this);
        row1->addWidget(spLbl);

        m_spacingSpin = new QDoubleSpinBox(this);
        m_spacingSpin->setObjectName(QStringLiteral("patternSpacingSpin"));
        m_spacingSpin->setRange(0.1, 10000.0);
        m_spacingSpin->setDecimals(2);
        m_spacingSpin->setSuffix(QStringLiteral(" mm"));
        m_spacingSpin->setValue(20.0);
        m_spacingSpin->setFixedWidth(86);
        connect(m_spacingSpin, qOverload<double>(&QDoubleSpinBox::valueChanged), this, [this](double) {
            Q_EMIT parametersChanged();
        });
        row1->addWidget(m_spacingSpin);
    }

    auto* angLbl = new QLabel(m_mode == Mode::Linear ? tr("Angle") : tr("Span"), this);
    row1->addWidget(angLbl);

    m_angleSpin = new QDoubleSpinBox(this);
    m_angleSpin->setObjectName(QStringLiteral("patternAngleSpin"));
    m_angleSpin->setRange(m_mode == Mode::Linear ? -360.0 : 1.0, 360.0);
    m_angleSpin->setDecimals(1);
    m_angleSpin->setSuffix(QStringLiteral("°"));
    m_angleSpin->setValue(m_mode == Mode::Linear ? 0.0 : 360.0);
    m_angleSpin->setFixedWidth(74);
    connect(m_angleSpin, qOverload<double>(&QDoubleSpinBox::valueChanged), this, [this](double) {
        Q_EMIT parametersChanged();
    });
    row1->addWidget(m_angleSpin);

    m_flipBtn = new QToolButton(this);
    m_flipBtn->setObjectName(QStringLiteral("patternFlipBtn"));
    m_flipBtn->setCheckable(true);
    m_flipBtn->setText(QStringLiteral("⇄"));
    m_flipBtn->setToolTip(tr("Flip pattern direction"));
    connect(m_flipBtn, &QToolButton::toggled, this, [this](bool) { Q_EMIT parametersChanged(); });
    row1->addWidget(m_flipBtn);

    if (m_mode == Mode::Circular) {
        m_equalBtn = new QToolButton(this);
        m_equalBtn->setObjectName(QStringLiteral("patternEqualBtn"));
        m_equalBtn->setCheckable(true);
        m_equalBtn->setChecked(true);
        m_equalBtn->setText(tr("Equal"));
        m_equalBtn->setToolTip(tr("Distribute instances evenly across the total angle"));
        connect(m_equalBtn, &QToolButton::toggled, this, [this](bool) {
            Q_EMIT parametersChanged();
        });
        row1->addWidget(m_equalBtn);
    }

    m_constrainBtn = new QToolButton(this);
    m_constrainBtn->setObjectName(QStringLiteral("patternConstrainBtn"));
    m_constrainBtn->setCheckable(true);
    m_constrainBtn->setChecked(true);
    m_constrainBtn->setText(tr("Constrain"));
    m_constrainBtn->setToolTip(tr("Automatically add Equal and spacing/pitch constraints"));
    row1->addWidget(m_constrainBtn);

    m_applyBtn = new QToolButton(this);
    m_applyBtn->setObjectName(QStringLiteral("patternApplyBtn"));
    m_applyBtn->setText(QStringLiteral("✓"));
    m_applyBtn->setToolTip(tr("Create pattern (Enter)"));
    connect(m_applyBtn, &QToolButton::clicked, this, &SketchPatternPill::applyRequested);
    row1->addWidget(m_applyBtn);

    m_cancelBtn = new QToolButton(this);
    m_cancelBtn->setObjectName(QStringLiteral("patternCancelBtn"));
    m_cancelBtn->setText(QStringLiteral("✕"));
    m_cancelBtn->setToolTip(tr("Cancel (Esc)"));
    connect(m_cancelBtn, &QToolButton::clicked, this, &SketchPatternPill::cancelRequested);
    row1->addWidget(m_cancelBtn);

    outer->addLayout(row1);

    if (m_mode == Mode::Circular) {
        m_centerLabel = new QLabel(tr("Center: (0.0, 0.0) — click canvas to reposition"), this);
        m_centerLabel->setStyleSheet(QStringLiteral("color:#475569; font-size:10px; font-weight:500;"));
        outer->addWidget(m_centerLabel);
    }
}

int SketchPatternPill::count() const
{
    return m_countSpin ? m_countSpin->value() : 3;
}

double SketchPatternPill::spacingMm() const
{
    return m_spacingSpin ? m_spacingSpin->value() : 20.0;
}

double SketchPatternPill::angleDeg() const
{
    return m_angleSpin ? m_angleSpin->value() : 0.0;
}

bool SketchPatternPill::isFlipped() const
{
    return m_flipBtn && m_flipBtn->isChecked();
}

bool SketchPatternPill::isEqualSpacing() const
{
    return m_equalBtn ? m_equalBtn->isChecked() : true;
}

bool SketchPatternPill::isAutoConstrain() const
{
    return m_constrainBtn && m_constrainBtn->isChecked();
}

void SketchPatternPill::setCount(int n)
{
    if (m_countSpin) {
        m_countSpin->setValue(n);
    }
}

void SketchPatternPill::setSpacingMm(double mm)
{
    if (m_spacingSpin) {
        m_spacingSpin->setValue(mm);
    }
}

void SketchPatternPill::setAngleDeg(double deg)
{
    if (m_angleSpin) {
        m_angleSpin->setValue(deg);
    }
}

void SketchPatternPill::setCenterHint(double cx, double cy)
{
    if (m_centerLabel) {
        m_centerLabel->setText(
            tr("Center: (%1, %2) — click canvas to reposition")
                .arg(cx, 0, 'f', 1)
                .arg(cy, 0, 'f', 1)
        );
        adjustSize();
    }
}

void SketchPatternPill::updateGeometryInParent()
{
    if (!parentWidget() || m_userMoved) {
        return;
    }
    adjustSize();
    const QRect pr = parentWidget()->rect();
    const QSize sz = sizeHint();
    const int x = pr.left() + std::max(10, (pr.width() - sz.width()) / 2);
    const int y = pr.top() + 56;
    setGeometry(QRect(QPoint(x, y), sz));
    raise();
}

void SketchPatternPill::mousePressEvent(QMouseEvent* event)
{
    if (event->button() == Qt::LeftButton) {
        m_dragging = true;
        m_dragOffset = event->globalPosition().toPoint() - frameGeometry().topLeft();
        event->accept();
        return;
    }
    QFrame::mousePressEvent(event);
}

void SketchPatternPill::mouseMoveEvent(QMouseEvent* event)
{
    if (m_dragging && (event->buttons() & Qt::LeftButton)) {
        m_userMoved = true;
        move(event->globalPosition().toPoint() - m_dragOffset);
        event->accept();
        return;
    }
    QFrame::mouseMoveEvent(event);
}

void SketchPatternPill::mouseReleaseEvent(QMouseEvent* event)
{
    if (event->button() == Qt::LeftButton && m_dragging) {
        m_dragging = false;
        event->accept();
        return;
    }
    QFrame::mouseReleaseEvent(event);
}

void SketchPatternPill::keyPressEvent(QKeyEvent* event)
{
    if (event->key() == Qt::Key_Return || event->key() == Qt::Key_Enter) {
        Q_EMIT applyRequested();
        event->accept();
        return;
    }
    if (event->key() == Qt::Key_Escape) {
        Q_EMIT cancelRequested();
        event->accept();
        return;
    }
    QFrame::keyPressEvent(event);
}

}  // namespace SketcherGui
