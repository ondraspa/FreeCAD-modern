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
#include <QToolButton>

#include "IsolateOverlayBar.h"

namespace Gui
{

IsolateOverlayBar::IsolateOverlayBar(QWidget* parent)
    : QFrame(parent)
{
    setObjectName(QStringLiteral("IsolateOverlayBar"));
    setFrameShape(QFrame::StyledPanel);
    setAttribute(Qt::WA_StyledBackground, true);
    setFocusPolicy(Qt::NoFocus);

    auto* layout = new QHBoxLayout(this);
    layout->setContentsMargins(8, 3, 6, 3);
    layout->setSpacing(6);

    m_statusLabel = new QLabel(tr("Isolating"), this);
    m_statusLabel->setObjectName(QStringLiteral("isolateStatusLabel"));
    layout->addWidget(m_statusLabel);

    m_hiddenBtn = new QToolButton(this);
    m_hiddenBtn->setObjectName(QStringLiteral("isolateModeHidden"));
    m_hiddenBtn->setCheckable(true);
    m_hiddenBtn->setAutoRaise(true);
    m_hiddenBtn->setFocusPolicy(Qt::NoFocus);
    m_hiddenBtn->setText(tr("Hidden"));
    connect(m_hiddenBtn, &QToolButton::clicked, this, [this]() {
        if (m_mode != ContextMode::Hidden) {
            setModeUi(ContextMode::Hidden);
            Q_EMIT contextModeChanged(ContextMode::Hidden);
        }
        else {
            m_hiddenBtn->setChecked(true);
        }
    });
    layout->addWidget(m_hiddenBtn);

    m_transparentBtn = new QToolButton(this);
    m_transparentBtn->setObjectName(QStringLiteral("isolateModeTransparent"));
    m_transparentBtn->setCheckable(true);
    m_transparentBtn->setAutoRaise(true);
    m_transparentBtn->setFocusPolicy(Qt::NoFocus);
    m_transparentBtn->setText(tr("Transparent"));
    connect(m_transparentBtn, &QToolButton::clicked, this, [this]() {
        if (m_mode != ContextMode::Transparent) {
            setModeUi(ContextMode::Transparent);
            Q_EMIT contextModeChanged(ContextMode::Transparent);
        }
        else {
            m_transparentBtn->setChecked(true);
        }
    });
    layout->addWidget(m_transparentBtn);

    m_exitBtn = new QToolButton(this);
    m_exitBtn->setObjectName(QStringLiteral("isolateExitButton"));
    m_exitBtn->setFocusPolicy(Qt::NoFocus);
    m_exitBtn->setText(tr("Exit Isolate"));
    connect(m_exitBtn, &QToolButton::clicked, this, &IsolateOverlayBar::exitRequested);
    layout->addWidget(m_exitBtn);

    setModeUi(ContextMode::Hidden);
    hide();
}

void IsolateOverlayBar::setModeUi(ContextMode mode)
{
    m_mode = mode;
    m_hiddenBtn->setChecked(mode == ContextMode::Hidden);
    m_transparentBtn->setChecked(mode == ContextMode::Transparent);
}

void IsolateOverlayBar::showIsolating(int isolatedCount, ContextMode mode)
{
    m_isolatedCount = std::max(0, isolatedCount);
    m_statusLabel->setText(
        m_isolatedCount == 1 ? tr("Isolating 1 object")
                             : tr("Isolating %1 objects").arg(m_isolatedCount)
    );
    setModeUi(mode);
    adjustSize();
    show();
    raise();
}

void IsolateOverlayBar::dismiss()
{
    m_isolatedCount = 0;
    hide();
}

IsolateOverlayBar::ContextMode IsolateOverlayBar::contextMode() const
{
    return m_mode;
}

int IsolateOverlayBar::isolatedCount() const
{
    return m_isolatedCount;
}

void IsolateOverlayBar::updateGeometryInRect(const QRect& hostRect, int topOffsetPx)
{
    if (!hostRect.isValid()) {
        return;
    }
    adjustSize();
    const QSize sz = sizeHint();
    const int x = hostRect.left() + std::max(8, (hostRect.width() - sz.width()) / 2);
    const int y = hostRect.top() + topOffsetPx;
    setGeometry(QRect(QPoint(x, y), sz));
    raise();
}

}  // namespace Gui
