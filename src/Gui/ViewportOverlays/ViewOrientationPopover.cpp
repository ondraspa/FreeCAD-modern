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

#include <QAction>
#include <QFrame>
#include <QGridLayout>
#include <QGuiApplication>
#include <QHBoxLayout>
#include <QKeyEvent>
#include <QLabel>
#include <QScreen>
#include <QToolButton>
#include <QVBoxLayout>

#include <Gui/Action.h>
#include <Gui/Application.h>
#include <Gui/BitmapFactory.h>
#include <Gui/Command.h>

#include "ViewOrientationPopover.h"

namespace Gui
{

namespace
{

constexpr int kViewIconPx = 20;
constexpr int kQuickActionIconPx = 16;

QIcon iconForCommand(const std::string& commandName, const QString& fallbackIcon)
{
    if (Application::Instance) {
        if (Command* cmd = Application::Instance->commandManager().getCommandByName(commandName.c_str())) {
            if (Action* act = cmd->getAction()) {
                if (!act->icon().isNull()) {
                    return act->icon();
                }
            }
            if (const char* pixmap = cmd->getPixmap(); pixmap && *pixmap) {
                QIcon ic = BitmapFactory().iconFromTheme(pixmap);
                if (!ic.isNull()) {
                    return ic;
                }
            }
        }
    }
    if (!fallbackIcon.isEmpty()) {
        return BitmapFactory().iconFromTheme(fallbackIcon.toUtf8().constData());
    }
    return {};
}

}  // namespace

std::vector<ViewOrientationPopover::ViewEntry> ViewOrientationPopover::defaultOrientationEntries()
{
    return {
        {tr("Top"), "Std_ViewTop", QStringLiteral("view-top"), QStringLiteral("2")},
        {tr("Isometric"), "Std_ViewIsometric", QStringLiteral("view-isometric"), QStringLiteral("0")},
        {tr("Dimetric"), "Std_ViewDimetric", QStringLiteral("Std_ViewDimetric"), QStringLiteral("")},
        {tr("Left"), "Std_ViewLeft", QStringLiteral("view-left"), QStringLiteral("6")},
        {tr("Front"), "Std_ViewFront", QStringLiteral("view-front"), QStringLiteral("1")},
        {tr("Right"), "Std_ViewRight", QStringLiteral("view-right"), QStringLiteral("3")},
        {tr("Bottom"), "Std_ViewBottom", QStringLiteral("view-bottom"), QStringLiteral("5")},
        {tr("Rear"), "Std_ViewRear", QStringLiteral("view-rear"), QStringLiteral("4")},
        {tr("Trimetric"), "Std_ViewTrimetric", QStringLiteral("Std_ViewTrimetric"), QStringLiteral("")},
    };
}

std::vector<ViewOrientationPopover::ViewEntry> ViewOrientationPopover::defaultQuickActionEntries()
{
    return {
        {tr("Normal To"), "Std_AlignToSelection", QStringLiteral("view-rotate-left"), QStringLiteral("N")},
        {tr("Fit All"), "Std_ViewFitAll", QStringLiteral("zoom-all"), QStringLiteral("F")},
        {tr("Section Cut"), "Std_ToggleClipPlane", QStringLiteral("Std_ToggleClipPlane"), QStringLiteral("")},
    };
}

ViewOrientationPopover::ViewOrientationPopover(QWidget* parent)
    : QFrame(parent, Qt::Popup | Qt::FramelessWindowHint)
{
    setObjectName(QStringLiteral("ViewOrientationPopover"));
    setFrameShape(QFrame::StyledPanel);
    setAttribute(Qt::WA_StyledBackground, true);

    auto* root = new QVBoxLayout(this);
    root->setContentsMargins(8, 6, 8, 8);
    root->setSpacing(6);

    // Header row
    auto* headerRow = new QHBoxLayout();
    headerRow->setContentsMargins(2, 0, 2, 0);
    headerRow->setSpacing(8);

    auto* title = new QLabel(tr("View Orientation"), this);
    title->setObjectName(QStringLiteral("viewOrientationHeader"));
    headerRow->addWidget(title);

    headerRow->addStretch(1);

    auto* shortcutBadge = new QLabel(QStringLiteral("Shift+Space"), this);
    shortcutBadge->setObjectName(QStringLiteral("viewOrientationShortcutBadge"));
    headerRow->addWidget(shortcutBadge);

    root->addLayout(headerRow);

    // 3x3 Orthographic & Axonometric orientation grid
    m_gridLayout = new QGridLayout();
    m_gridLayout->setContentsMargins(0, 0, 0, 0);
    m_gridLayout->setHorizontalSpacing(4);
    m_gridLayout->setVerticalSpacing(4);

    const auto orientations = defaultOrientationEntries();
    for (int i = 0; i < static_cast<int>(orientations.size()); ++i) {
        QToolButton* btn = createViewButton(orientations[i], false);
        m_gridLayout->addWidget(btn, i / 3, i % 3);
        ++m_orientationCount;
    }
    root->addLayout(m_gridLayout);

    // Hairline separator
    auto* sep = new QFrame(this);
    sep->setObjectName(QStringLiteral("viewOrientationSeparator"));
    sep->setFrameShape(QFrame::HLine);
    sep->setFixedHeight(1);
    root->addWidget(sep);

    // Quick view action strip
    m_quickBarLayout = new QHBoxLayout();
    m_quickBarLayout->setContentsMargins(0, 0, 0, 0);
    m_quickBarLayout->setSpacing(4);

    const auto quickActions = defaultQuickActionEntries();
    for (const auto& entry : quickActions) {
        QToolButton* btn = createViewButton(entry, true);
        m_quickBarLayout->addWidget(btn, 1);
        ++m_quickActionCount;
    }
    root->addLayout(m_quickBarLayout);
}

QToolButton* ViewOrientationPopover::createViewButton(const ViewEntry& entry, bool compactAction)
{
    auto* btn = new QToolButton(this);
    btn->setObjectName(
        compactAction
            ? QStringLiteral("viewOrientationAction_%1").arg(QString::fromStdString(entry.commandName))
            : QStringLiteral("viewOrientationBtn_%1").arg(QString::fromStdString(entry.commandName))
    );
    btn->setProperty("viewOrientKind", compactAction ? QStringLiteral("action") : QStringLiteral("cube"));
    btn->setAutoRaise(true);
    btn->setText(entry.label);
    btn->setIcon(iconForCommand(entry.commandName, entry.fallbackIconName));

    if (compactAction) {
        btn->setToolButtonStyle(Qt::ToolButtonTextBesideIcon);
        btn->setIconSize(QSize(kQuickActionIconPx, kQuickActionIconPx));
        btn->setMinimumHeight(26);
    }
    else {
        btn->setToolButtonStyle(Qt::ToolButtonTextUnderIcon);
        btn->setIconSize(QSize(kViewIconPx, kViewIconPx));
        btn->setMinimumSize(78, 48);
    }

    QString tip = entry.label;
    if (!entry.shortcutHint.isEmpty()) {
        tip += QStringLiteral(" (%1)").arg(entry.shortcutHint);
    }
    btn->setToolTip(tip);

    const std::string cmdName = entry.commandName;
    connect(btn, &QToolButton::clicked, this, [this, cmdName]() {
        invokeCommand(cmdName);
    });
    return btn;
}

void ViewOrientationPopover::invokeCommand(const std::string& commandName)
{
    hide();
    if (Application::Instance) {
        Application::Instance->commandManager().runCommandByName(commandName.c_str());
    }
    Q_EMIT commandTriggered(QString::fromStdString(commandName));
}

void ViewOrientationPopover::showAt(const QPoint& globalPos)
{
    // Refresh icons lazily in case commands were initialized after popover construction
    for (const auto& entry : defaultOrientationEntries()) {
        const QString objName
            = QStringLiteral("viewOrientationBtn_%1").arg(QString::fromStdString(entry.commandName));
        if (auto* btn = findChild<QToolButton*>(objName)) {
            QIcon ic = iconForCommand(entry.commandName, entry.fallbackIconName);
            if (!ic.isNull()) {
                btn->setIcon(ic);
            }
        }
    }
    for (const auto& entry : defaultQuickActionEntries()) {
        const QString objName
            = QStringLiteral("viewOrientationAction_%1").arg(QString::fromStdString(entry.commandName));
        if (auto* btn = findChild<QToolButton*>(objName)) {
            QIcon ic = iconForCommand(entry.commandName, entry.fallbackIconName);
            if (!ic.isNull()) {
                btn->setIcon(ic);
            }
        }
    }

    adjustSize();
    positionAt(globalPos);
    show();
    raise();
    setFocus(Qt::PopupFocusReason);
}

void ViewOrientationPopover::dismiss()
{
    if (isVisible()) {
        hide();
    }
}

int ViewOrientationPopover::orientationButtonCount() const
{
    return m_orientationCount;
}

int ViewOrientationPopover::quickActionButtonCount() const
{
    return m_quickActionCount;
}

void ViewOrientationPopover::positionAt(const QPoint& globalPos)
{
    const QSize sz = sizeHint();
    QPoint pos(globalPos.x() - sz.width() / 2, globalPos.y() - sz.height() / 2);

    QScreen* screen = QGuiApplication::screenAt(globalPos);
    if (!screen) {
        screen = QGuiApplication::primaryScreen();
    }
    if (screen) {
        const QRect avail = screen->availableGeometry();
        pos.setX(std::clamp(pos.x(), avail.left() + 8, std::max(avail.left() + 8, avail.right() - sz.width() - 8)));
        pos.setY(std::clamp(pos.y(), avail.top() + 8, std::max(avail.top() + 8, avail.bottom() - sz.height() - 8)));
    }
    move(pos);
}

void ViewOrientationPopover::keyPressEvent(QKeyEvent* event)
{
    if (!event) {
        return;
    }

    switch (event->key()) {
        case Qt::Key_Escape:
            hide();
            event->accept();
            return;
        case Qt::Key_0:
            invokeCommand("Std_ViewIsometric");
            event->accept();
            return;
        case Qt::Key_1:
            invokeCommand("Std_ViewFront");
            event->accept();
            return;
        case Qt::Key_2:
            invokeCommand("Std_ViewTop");
            event->accept();
            return;
        case Qt::Key_3:
            invokeCommand("Std_ViewRight");
            event->accept();
            return;
        case Qt::Key_4:
            invokeCommand("Std_ViewRear");
            event->accept();
            return;
        case Qt::Key_5:
            invokeCommand("Std_ViewBottom");
            event->accept();
            return;
        case Qt::Key_6:
            invokeCommand("Std_ViewLeft");
            event->accept();
            return;
        case Qt::Key_N:
            invokeCommand("Std_AlignToSelection");
            event->accept();
            return;
        case Qt::Key_F:
            invokeCommand("Std_ViewFitAll");
            event->accept();
            return;
        default:
            break;
    }

    QFrame::keyPressEvent(event);
}

}  // namespace Gui

#include "moc_ViewOrientationPopover.cpp"
