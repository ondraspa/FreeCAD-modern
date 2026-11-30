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
#include <cmath>
#include <numbers>

#include <QAction>
#include <QColor>
#include <QFont>
#include <QFontMetrics>
#include <QPainter>
#include <QPainterPath>
#include <QPalette>
#include <QPen>

#include <Gui/Action.h>
#include <Gui/Application.h>
#include <Gui/BitmapFactory.h>
#include <Gui/Command.h>

#include "MouseGestureWheel.h"

namespace Gui
{

namespace
{

constexpr int kWheelSizePx = 228;
constexpr double kOuterRadius = 104.0;
constexpr double kInnerRadius = 26.0;
constexpr double kIconOrbitRadius = 64.0;
constexpr int kIconDrawPx = 22;

}  // namespace

MouseGestureWheel::MouseGestureWheel(QWidget* parent)
    : QWidget(
          parent,
          Qt::ToolTip | Qt::FramelessWindowHint | Qt::WindowStaysOnTopHint
              | Qt::WindowTransparentForInput
      )
{
    setObjectName(QStringLiteral("MouseGestureWheel"));
    setAttribute(Qt::WA_TranslucentBackground, true);
    setAttribute(Qt::WA_ShowWithoutActivating, true);
    setAttribute(Qt::WA_TransparentForMouseEvents, true);
    setFixedSize(kWheelSizePx, kWheelSizePx);
}

std::vector<std::string> MouseGestureWheel::defaultCommandsForContext(
    const std::string& contextId,
    int sectorCount
)
{
    const bool eight = (sectorCount >= 8);

    if (contextId == "Sketch") {
        if (eight) {
            return {
                "Sketcher_CreateLine",
                "Sketcher_CreateArc",
                "Sketcher_CreateCircle",
                "Sketcher_Trimming",
                "Sketcher_CreateRectangle",
                "Sketcher_CreateFillet",
                "Sketcher_Dimension",
                "Sketcher_ToggleConstruction",
            };
        }
        return {
            "Sketcher_CreateLine",
            "Sketcher_CreateCircle",
            "Sketcher_CreateRectangle",
            "Sketcher_Dimension",
        };
    }

    if (contextId == "Drawing") {
        if (eight) {
            return {
                "Drawing_SmartDimension",
                "Drawing_InsertView",
                "Drawing_ProjectedView",
                "Drawing_AutoCentermarks",
                "Drawing_SectionView",
                "Drawing_BomTable",
                "Drawing_DetailView",
                "Drawing_UpdateDrawing",
            };
        }
        return {
            "Drawing_SmartDimension",
            "Drawing_ProjectedView",
            "Drawing_SectionView",
            "Drawing_DetailView",
        };
    }

    if (contextId == "Assembly") {
        if (eight) {
            return {
                "Assembly_SmartMate",
                "Assembly_Insert",
                "Assembly_ToggleGrounded",
                "Assembly_ViewMates",
                "Assembly_InterferenceDetection",
                "Assembly_CreateView",
                "Assembly_SolveAssembly",
                "Std_ViewIsometric",
            };
        }
        return {
            "Assembly_SmartMate",
            "Assembly_Insert",
            "Assembly_ToggleGrounded",
            "Assembly_InterferenceDetection",
        };
    }

    // Default 3D Part SolidWorks view orientation gesture wheel
    if (eight) {
        return {
            "Std_ViewTop",
            "Std_ViewIsometric",
            "Std_ViewRight",
            "Std_ViewFitAll",
            "Std_ViewFront",
            "Std_ViewBottom",
            "Std_ViewLeft",
            "Std_ViewBack",
        };
    }
    return {
        "Std_ViewTop",
        "Std_ViewRight",
        "Std_ViewFront",
        "Std_ViewLeft",
    };
}

int MouseGestureWheel::sectorIndexForDelta(
    const QPoint& deltaFromCenter,
    int sectorCount,
    int deadZonePx
)
{
    if (sectorCount <= 0) {
        return -1;
    }
    const double dist = std::hypot(
        static_cast<double>(deltaFromCenter.x()),
        static_cast<double>(deltaFromCenter.y())
    );
    if (dist < static_cast<double>(deadZonePx)) {
        return -1;
    }

    // Angle clockwise from North (0 = Up, pi/2 = Right, pi = Down, 3pi/2 = Left).
    // Screen coordinates have +Y downward, so North is (0, -1).
    double angle = std::atan2(
        static_cast<double>(deltaFromCenter.x()),
        static_cast<double>(-deltaFromCenter.y())
    );
    if (angle < 0.0) {
        angle += 2.0 * std::numbers::pi;
    }

    const double sectorAngle = (2.0 * std::numbers::pi) / static_cast<double>(sectorCount);
    const double shifted = std::fmod(angle + sectorAngle * 0.5, 2.0 * std::numbers::pi);
    const int idx = static_cast<int>(std::floor(shifted / sectorAngle));
    return std::clamp(idx, 0, sectorCount - 1);
}

QString MouseGestureWheel::cleanCommandLabel(const QString& raw)
{
    QString text = raw;
    text.remove(QLatin1Char('&'));
    text = text.trimmed();
    if (text.endsWith(QStringLiteral("..."))) {
        text.chop(3);
    }
    if (text.endsWith(QChar(0x2026))) {
        text.chop(1);
    }
    if (text.size() > 14) {
        text = text.left(13) + QChar(0x2026);
    }
    return text;
}

void MouseGestureWheel::beginGesture(
    const QPoint& globalCenter,
    const std::vector<std::string>& commandNames
)
{
    m_slots.clear();
    m_slots.reserve(commandNames.size());

    CommandManager* cmdMgr = Application::Instance ? &Application::Instance->commandManager() : nullptr;

    for (const std::string& cmdName : commandNames) {
        MouseGestureSlot slot;
        slot.commandName = cmdName;
        if (cmdMgr) {
            if (Command* cmd = cmdMgr->getCommandByName(cmdName.c_str())) {
                if (Action* act = cmd->getAction()) {
                    slot.icon = act->icon();
                    slot.label = cleanCommandLabel(act->text());
                }
                if (slot.icon.isNull() && cmd->getPixmap() && cmd->getPixmap()[0] != '\0') {
                    slot.icon = BitmapFactory().iconFromTheme(cmd->getPixmap());
                }
                if (slot.label.isEmpty() && cmd->getMenuText()) {
                    slot.label = cleanCommandLabel(QString::fromUtf8(cmd->getMenuText()));
                }
            }
        }
        if (slot.label.isEmpty()) {
            slot.label = cleanCommandLabel(QString::fromStdString(cmdName));
        }
        m_slots.push_back(std::move(slot));
    }

    m_anchorGlobal = globalCenter;
    m_cursorDelta = QPoint(0, 0);
    m_activeSector = -1;
    m_active = !m_slots.empty();

    if (m_active) {
        move(globalCenter.x() - width() / 2, globalCenter.y() - height() / 2);
        show();
        raise();
        update();
    }
}

void MouseGestureWheel::updateCursor(const QPoint& globalPos)
{
    if (!m_active) {
        return;
    }
    m_cursorDelta = globalPos - m_anchorGlobal;
    const int nextSector = sectorIndexForDelta(
        m_cursorDelta,
        static_cast<int>(m_slots.size()),
        kDefaultDeadZonePx
    );
    if (nextSector != m_activeSector) {
        m_activeSector = nextSector;
    }
    update();
}

std::string MouseGestureWheel::finishGesture(const QPoint& globalPos)
{
    if (!m_active) {
        return {};
    }
    updateCursor(globalPos);
    std::string chosen;
    if (m_activeSector >= 0 && static_cast<std::size_t>(m_activeSector) < m_slots.size()) {
        chosen = m_slots[static_cast<std::size_t>(m_activeSector)].commandName;
    }
    cancelGesture();
    return chosen;
}

void MouseGestureWheel::cancelGesture()
{
    m_active = false;
    m_activeSector = -1;
    m_cursorDelta = QPoint(0, 0);
    hide();
}

void MouseGestureWheel::paintEvent(QPaintEvent* /*event*/)
{
    if (m_slots.empty()) {
        return;
    }

    QPainter painter(this);
    painter.setRenderHint(QPainter::Antialiasing, true);
    painter.setRenderHint(QPainter::SmoothPixmapTransform, true);

    const QPointF center(width() * 0.5, height() * 0.5);
    const QColor baseBg = palette().color(QPalette::Window);
    const bool darkTheme = baseBg.lightness() < 128;

    const QColor ringFill = darkTheme ? QColor(28, 33, 42, 224) : QColor(248, 250, 252, 232);
    const QColor ringBorder = darkTheme ? QColor(148, 163, 184, 120) : QColor(100, 116, 139, 140);
    const QColor dividerColor = darkTheme ? QColor(148, 163, 184, 58) : QColor(100, 116, 139, 64);
    const QColor labelColor = darkTheme ? QColor(226, 232, 240) : QColor(30, 41, 59);
    const QColor accent(37, 99, 235);

    const int n = static_cast<int>(m_slots.size());
    const double stepDeg = 360.0 / static_cast<double>(n);

    // Outer translucent annulus
    QPainterPath outerPath;
    outerPath.addEllipse(center, kOuterRadius, kOuterRadius);
    QPainterPath innerPath;
    innerPath.addEllipse(center, kInnerRadius, kInnerRadius);
    QPainterPath ringPath = outerPath.subtracted(innerPath);

    painter.setPen(QPen(ringBorder, 1.4));
    painter.setBrush(ringFill);
    painter.drawPath(ringPath);

    // Highlight active sector wedge
    if (m_activeSector >= 0 && m_activeSector < n) {
        // Qt angles are counter-clockwise from 3 o'clock (0 deg = East, 90 deg = North).
        const double centerQtDeg = 90.0 - static_cast<double>(m_activeSector) * stepDeg;
        const double startQtDeg = centerQtDeg - stepDeg * 0.5;
        const QRectF outerRect(
            center.x() - kOuterRadius,
            center.y() - kOuterRadius,
            kOuterRadius * 2.0,
            kOuterRadius * 2.0
        );
        const QRectF innerRect(
            center.x() - kInnerRadius,
            center.y() - kInnerRadius,
            kInnerRadius * 2.0,
            kInnerRadius * 2.0
        );

        QPainterPath wedge;
        wedge.arcMoveTo(outerRect, startQtDeg);
        wedge.arcTo(outerRect, startQtDeg, stepDeg);
        wedge.arcTo(innerRect, startQtDeg + stepDeg, -stepDeg);
        wedge.closeSubpath();

        painter.setPen(Qt::NoPen);
        painter.setBrush(QColor(accent.red(), accent.green(), accent.blue(), darkTheme ? 105 : 64));
        painter.drawPath(wedge);

        // Crisp accent outer rim arc on active sector
        painter.setPen(QPen(accent, 3.0, Qt::SolidLine, Qt::RoundCap));
        painter.setBrush(Qt::NoBrush);
        painter.drawArc(
            outerRect,
            static_cast<int>(std::round(startQtDeg * 16.0)),
            static_cast<int>(std::round(stepDeg * 16.0))
        );
    }

    // Radial sector dividers
    painter.setPen(QPen(dividerColor, 1.0));
    for (int i = 0; i < n; ++i) {
        const double rad = ((static_cast<double>(i) - 0.5) * stepDeg - 90.0)
            * std::numbers::pi / 180.0;
        const QPointF p0(center.x() + kInnerRadius * std::cos(rad), center.y() + kInnerRadius * std::sin(rad));
        const QPointF p1(center.x() + kOuterRadius * std::cos(rad), center.y() + kOuterRadius * std::sin(rad));
        painter.drawLine(p0, p1);
    }

    // Center dead-zone circle + pointer ray
    painter.setPen(QPen(ringBorder, 1.2));
    painter.setBrush(darkTheme ? QColor(15, 23, 42, 190) : QColor(255, 255, 255, 215));
    painter.drawEllipse(center, kInnerRadius, kInnerRadius);

    const double deltaLen = std::hypot(
        static_cast<double>(m_cursorDelta.x()),
        static_cast<double>(m_cursorDelta.y())
    );
    if (deltaLen > 4.0) {
        const double clamped = std::min(deltaLen, kOuterRadius - 6.0);
        const QPointF tip(
            center.x() + (m_cursorDelta.x() / deltaLen) * clamped,
            center.y() + (m_cursorDelta.y() / deltaLen) * clamped
        );
        painter.setPen(QPen(m_activeSector >= 0 ? accent : ringBorder, 2.0, Qt::SolidLine, Qt::RoundCap));
        painter.drawLine(center, tip);
        painter.setBrush(m_activeSector >= 0 ? accent : ringBorder);
        painter.setPen(Qt::NoPen);
        painter.drawEllipse(tip, 3.5, 3.5);
    }

    // Icons and labels in each sector
    QFont labelFont = painter.font();
    labelFont.setPointSizeF(n <= 4 ? 8.5 : 7.5);
    painter.setFont(labelFont);
    const QFontMetrics fm(labelFont);

    for (int i = 0; i < n; ++i) {
        const double rad = (static_cast<double>(i) * stepDeg - 90.0) * std::numbers::pi / 180.0;
        const double orbit = (n <= 4) ? kIconOrbitRadius : (kIconOrbitRadius + 4.0);
        const QPointF slotCenter(
            center.x() + orbit * std::cos(rad),
            center.y() + orbit * std::sin(rad)
        );
        const bool isHovered = (i == m_activeSector);
        const auto& slot = m_slots[static_cast<std::size_t>(i)];

        if (!slot.icon.isNull()) {
            const QRect iconRect(
                static_cast<int>(std::round(slotCenter.x() - kIconDrawPx * 0.5)),
                static_cast<int>(std::round(slotCenter.y() - kIconDrawPx * 0.5 - (n <= 4 ? 7.0 : 4.0))),
                kIconDrawPx,
                kIconDrawPx
            );
            slot.icon.paint(&painter, iconRect, Qt::AlignCenter, isHovered ? QIcon::Active : QIcon::Normal);
        }

        if (n <= 4 || isHovered) {
            QFont f = labelFont;
            f.setBold(isHovered);
            painter.setFont(f);
            painter.setPen(isHovered ? (darkTheme ? QColor(255, 255, 255) : accent.darker(120)) : labelColor);
            const QRect textRect(
                static_cast<int>(std::round(slotCenter.x() - 42.0)),
                static_cast<int>(std::round(slotCenter.y() + (n <= 4 ? 7.0 : 9.0))),
                84,
                fm.height() + 2
            );
            painter.drawText(textRect, Qt::AlignHCenter | Qt::AlignTop, slot.label);
        }
    }
}

}  // namespace Gui
