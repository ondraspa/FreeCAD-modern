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
#include <QCoreApplication>
#include <QEvent>
#include <QGuiApplication>
#include <QHBoxLayout>
#include <QKeyEvent>
#include <QLabel>
#include <QLineEdit>
#include <QListWidget>
#include <QScreen>
#include <QTimer>
#include <QToolBar>
#include <QVBoxLayout>

#include <Gui/Action.h>
#include <Gui/Application.h>
#include <Gui/BitmapFactory.h>
#include <Gui/Command.h>

#include "ShortcutBarPopup.h"

namespace Gui
{

namespace
{

constexpr int kShortcutIconPx = 22;
constexpr int kItemsPerRow = 5;
constexpr std::size_t kMaxInlineMatches = 7;

QString stripAccelMnemonic(const QString& raw)
{
    QString out;
    out.reserve(raw.size());
    for (int i = 0; i < raw.size(); ++i) {
        if (raw[i] == QLatin1Char('&')) {
            if (i + 1 < raw.size() && raw[i + 1] == QLatin1Char('&')) {
                out.append(QLatin1Char('&'));
                ++i;
            }
            continue;
        }
        out.append(raw[i]);
    }
    return out.trimmed();
}

}  // namespace

ShortcutBarPopup::ShortcutBarPopup(QWidget* parent)
    : QFrame(parent, Qt::Popup | Qt::FramelessWindowHint)
{
    setObjectName(QStringLiteral("ShortcutBarPopup"));
    setFrameShape(QFrame::StyledPanel);
    setAttribute(Qt::WA_StyledBackground, true);

    auto* rootLayout = new QVBoxLayout(this);
    rootLayout->setContentsMargins(6, 5, 6, 6);
    rootLayout->setSpacing(4);

    auto* headerRow = new QHBoxLayout();
    headerRow->setContentsMargins(0, 0, 0, 0);
    headerRow->setSpacing(6);

    m_headerLabel = new QLabel(this);
    m_headerLabel->setObjectName(QStringLiteral("shortcutBarHeader"));
    headerRow->addWidget(m_headerLabel, 1);

    m_keyBadge = new QLabel(QStringLiteral("S"), this);
    m_keyBadge->setObjectName(QStringLiteral("shortcutBarKeyBadge"));
    headerRow->addWidget(m_keyBadge);
    rootLayout->addLayout(headerRow);

    m_rowsLayout = new QVBoxLayout();
    m_rowsLayout->setContentsMargins(0, 0, 0, 0);
    m_rowsLayout->setSpacing(2);
    rootLayout->addLayout(m_rowsLayout);

    m_searchEdit = new QLineEdit(this);
    m_searchEdit->setObjectName(QStringLiteral("shortcutBarSearch"));
    m_searchEdit->setPlaceholderText(
        QCoreApplication::translate("ShortcutBar", "Search commands...")
    );
    m_searchEdit->setClearButtonEnabled(true);
    m_searchEdit->installEventFilter(this);
    connect(m_searchEdit, &QLineEdit::textChanged, this, &ShortcutBarPopup::onSearchTextChanged);
    rootLayout->addWidget(m_searchEdit);

    m_resultsList = new QListWidget(this);
    m_resultsList->setObjectName(QStringLiteral("shortcutBarResults"));
    m_resultsList->setHorizontalScrollBarPolicy(Qt::ScrollBarAlwaysOff);
    m_resultsList->setIconSize(QSize(16, 16));
    m_resultsList->setSelectionMode(QAbstractItemView::SingleSelection);
    m_resultsList->setFocusPolicy(Qt::NoFocus);
    m_resultsList->hide();
    connect(m_resultsList, &QListWidget::itemClicked, this, &ShortcutBarPopup::onSearchItemActivated);
    connect(m_resultsList, &QListWidget::itemActivated, this, &ShortcutBarPopup::onSearchItemActivated);
    rootLayout->addWidget(m_resultsList);
}

void ShortcutBarPopup::clearRows()
{
    m_actionCount = 0;
    m_usingRawActions = false;
    m_rawActions.clear();
    m_searchEntries.clear();

    if (m_searchEdit) {
        const QSignalBlocker blocker(m_searchEdit);
        m_searchEdit->clear();
    }
    if (m_resultsList) {
        m_resultsList->clear();
        m_resultsList->hide();
    }

    while (QLayoutItem* item = m_rowsLayout->takeAt(0)) {
        if (QWidget* widget = item->widget()) {
            widget->deleteLater();
        }
        delete item;
    }
}

void ShortcutBarPopup::collectSearchEntries()
{
    m_searchEntries.clear();

    if (m_usingRawActions) {
        m_searchEntries.reserve(static_cast<std::size_t>(m_rawActions.size()));
        for (int i = 0; i < m_rawActions.size(); ++i) {
            QAction* act = m_rawActions.at(i);
            if (!act) {
                continue;
            }
            const QString clean = stripAccelMnemonic(act->text());
            m_searchEntries.push_back(CommandSearchEntry {
                .commandName = clean.toStdString(),
                .title = clean,
                .group = m_headerLabel->text(),
                .toolTip = act->toolTip(),
                .shortcut = act->shortcut().toString(QKeySequence::NativeText),
                .icon = act->icon(),
                .isActive = act->isEnabled(),
            });
        }
        return;
    }

    if (!Application::Instance) {
        return;
    }

    CommandManager& cmdMgr = Application::Instance->commandManager();
    const auto& allCmds = cmdMgr.getCommands();
    m_searchEntries.reserve(allCmds.size());

    for (const auto& [name, cmd] : allCmds) {
        if (!cmd || !cmd->getName()) {
            continue;
        }
        QString title;
        if (const char* mt = cmd->getMenuText(); mt && *mt) {
            title = stripAccelMnemonic(QCoreApplication::translate(cmd->className(), mt));
        }
        if (title.isEmpty()) {
            title = QString::fromLatin1(cmd->getName());
        }
        QString group;
        if (const char* grp = cmd->getGroupName(); grp && *grp) {
            group = QString::fromUtf8(grp);
        }
        QString tip;
        if (const char* tt = cmd->getToolTipText(); tt && *tt) {
            tip = QCoreApplication::translate(cmd->className(), tt);
        }
        QIcon icon;
        bool active = true;
        if (const Action* action = cmd->getAction()) {
            icon = action->icon();
            active = action->isEnabled();
        }
        if (icon.isNull()) {
            if (const char* pix = cmd->getPixmap(); pix && *pix) {
                icon = BitmapFactory().iconFromTheme(pix);
            }
        }

        m_searchEntries.push_back(CommandSearchEntry {
            .commandName = name,
            .title = title,
            .group = group,
            .toolTip = tip,
            .shortcut = QString::fromUtf8(cmd->getAccel() ? cmd->getAccel() : ""),
            .icon = icon,
            .isActive = active,
        });
    }
}

void ShortcutBarPopup::rebuildSearchResults(const QString& query)
{
    m_resultsList->clear();
    const QString trimmed = query.trimmed();
    if (trimmed.isEmpty()) {
        m_resultsList->hide();
        adjustSize();
        return;
    }

    if (m_searchEntries.empty()) {
        collectSearchEntries();
    }

    const auto ranked = CommandSearchPopup::rankEntries(m_searchEntries, trimmed, kMaxInlineMatches);
    for (const auto& entry : ranked) {
        QString label = entry.title;
        if (!entry.group.isEmpty()) {
            label += QStringLiteral("  ·  ") + entry.group;
        }
        auto* item = new QListWidgetItem(entry.icon, label);
        item->setData(Qt::UserRole, QString::fromStdString(entry.commandName));
        if (!entry.toolTip.isEmpty()) {
            item->setToolTip(entry.toolTip);
        }
        if (!entry.isActive) {
            item->setFlags(item->flags() & ~Qt::ItemIsEnabled);
        }
        m_resultsList->addItem(item);
    }

    if (m_resultsList->count() > 0) {
        m_resultsList->setCurrentRow(0);
        const int rowH = std::max(24, m_resultsList->sizeHintForRow(0));
        m_resultsList->setFixedHeight(std::min(196, rowH * m_resultsList->count() + 6));
        m_resultsList->show();
    }
    else {
        auto* emptyItem = new QListWidgetItem(
            QCoreApplication::translate("ShortcutBar", "No matching commands")
        );
        emptyItem->setFlags(Qt::NoItemFlags);
        m_resultsList->addItem(emptyItem);
        m_resultsList->setFixedHeight(30);
        m_resultsList->show();
    }

    adjustSize();
    if (!m_anchorPos.isNull()) {
        positionAt(m_anchorPos);
    }
}

bool ShortcutBarPopup::showForContext(
    const QString& contextLabel,
    const std::vector<std::string>& commands,
    const QPoint& globalPos
)
{
    clearRows();
    if (!Application::Instance || commands.empty()) {
        hide();
        return false;
    }

    CommandManager& cmdMgr = Application::Instance->commandManager();

    // Filter to currently registered commands first so rows pack evenly.
    std::vector<std::string> available;
    available.reserve(commands.size());
    for (const auto& cmdName : commands) {
        if (cmdMgr.getCommandByName(cmdName.c_str())) {
            available.push_back(cmdName);
        }
    }

    if (available.empty()) {
        hide();
        return false;
    }

    m_headerLabel->setText(contextLabel);
    m_anchorPos = globalPos;

    QToolBar* currentRow = nullptr;
    int countInRow = 0;

    for (const auto& cmdName : available) {
        if (!currentRow || countInRow >= kItemsPerRow) {
            currentRow = new QToolBar(this);
            currentRow->setObjectName(QStringLiteral("*shortcutBarRow"));
            currentRow->setMovable(false);
            currentRow->setFloatable(false);
            currentRow->setIconSize(QSize(kShortcutIconPx, kShortcutIconPx));
            currentRow->setToolButtonStyle(Qt::ToolButtonIconOnly);
            connect(currentRow, &QToolBar::actionTriggered, this, &ShortcutBarPopup::hide);
            m_rowsLayout->addWidget(currentRow);
            countInRow = 0;
        }
        if (cmdMgr.addTo(cmdName.c_str(), currentRow)) {
            ++countInRow;
            ++m_actionCount;
        }
    }

    if (m_actionCount == 0) {
        hide();
        return false;
    }

    adjustSize();
    positionAt(globalPos);
    show();
    setFocus(Qt::PopupFocusReason);
    return true;
}

bool ShortcutBarPopup::showForActions(
    const QString& contextLabel,
    const QList<QAction*>& actions,
    const QPoint& globalPos
)
{
    clearRows();
    if (actions.isEmpty()) {
        hide();
        return false;
    }

    m_usingRawActions = true;
    m_rawActions = actions;
    m_headerLabel->setText(contextLabel);
    m_anchorPos = globalPos;

    QToolBar* currentRow = nullptr;
    int countInRow = 0;

    for (QAction* action : actions) {
        if (!action) {
            continue;
        }
        if (!currentRow || countInRow >= kItemsPerRow) {
            currentRow = new QToolBar(this);
            currentRow->setObjectName(QStringLiteral("*shortcutBarRow"));
            currentRow->setMovable(false);
            currentRow->setFloatable(false);
            currentRow->setIconSize(QSize(kShortcutIconPx, kShortcutIconPx));
            currentRow->setToolButtonStyle(Qt::ToolButtonIconOnly);
            connect(currentRow, &QToolBar::actionTriggered, this, &ShortcutBarPopup::hide);
            m_rowsLayout->addWidget(currentRow);
            countInRow = 0;
        }
        currentRow->addAction(action);
        ++countInRow;
        ++m_actionCount;
    }

    if (m_actionCount == 0) {
        hide();
        return false;
    }

    adjustSize();
    positionAt(globalPos);
    show();
    setFocus(Qt::PopupFocusReason);
    return true;
}

int ShortcutBarPopup::actionCount() const
{
    return m_actionCount;
}

QString ShortcutBarPopup::headerText() const
{
    return m_headerLabel->text();
}

void ShortcutBarPopup::setSearchQuery(const QString& query)
{
    if (m_searchEdit) {
        m_searchEdit->setText(query);
    }
}

std::vector<std::string> ShortcutBarPopup::visibleSearchCommands() const
{
    std::vector<std::string> out;
    if (!m_resultsList || m_resultsList->isHidden()) {
        return out;
    }
    for (int i = 0; i < m_resultsList->count(); ++i) {
        const QListWidgetItem* item = m_resultsList->item(i);
        if (!item) {
            continue;
        }
        const QString cmd = item->data(Qt::UserRole).toString();
        if (!cmd.isEmpty()) {
            out.push_back(cmd.toStdString());
        }
    }
    return out;
}

std::string ShortcutBarPopup::triggerCurrentSearchMatch()
{
    if (!m_resultsList || m_resultsList->isHidden() || m_resultsList->count() == 0) {
        return {};
    }
    QListWidgetItem* item = m_resultsList->currentItem();
    if (!item) {
        item = m_resultsList->item(0);
    }
    if (!item) {
        return {};
    }
    const QString cmdStr = item->data(Qt::UserRole).toString();
    if (cmdStr.isEmpty()) {
        return {};
    }

    const std::string cmdName = cmdStr.toStdString();
    hide();

    if (m_usingRawActions) {
        for (QAction* act : m_rawActions) {
            if (act && stripAccelMnemonic(act->text()).toStdString() == cmdName) {
                act->trigger();
                return cmdName;
            }
        }
        return {};
    }

    if (Application::Instance) {
        QTimer::singleShot(0, [cmdName]() {
            if (Application::Instance) {
                Application::Instance->commandManager().runCommandByName(cmdName.c_str());
            }
        });
    }
    return cmdName;
}

void ShortcutBarPopup::onSearchTextChanged(const QString& text)
{
    rebuildSearchResults(text);
}

void ShortcutBarPopup::onSearchItemActivated(QListWidgetItem* item)
{
    if (!item) {
        return;
    }
    m_resultsList->setCurrentItem(item);
    triggerCurrentSearchMatch();
}

bool ShortcutBarPopup::eventFilter(QObject* watched, QEvent* event)
{
    if (watched == m_searchEdit && event && event->type() == QEvent::KeyPress) {
        auto* ke = static_cast<QKeyEvent*>(event);
        if (ke->key() == Qt::Key_Escape) {
            hide();
            return true;
        }
        if (ke->key() == Qt::Key_Down && m_resultsList && m_resultsList->isVisible()
            && m_resultsList->count() > 0) {
            const int next = std::min(m_resultsList->currentRow() + 1, m_resultsList->count() - 1);
            m_resultsList->setCurrentRow(next);
            return true;
        }
        if (ke->key() == Qt::Key_Up && m_resultsList && m_resultsList->isVisible()
            && m_resultsList->count() > 0) {
            const int prev = std::max(m_resultsList->currentRow() - 1, 0);
            m_resultsList->setCurrentRow(prev);
            return true;
        }
        if (ke->key() == Qt::Key_Return || ke->key() == Qt::Key_Enter) {
            triggerCurrentSearchMatch();
            return true;
        }
    }
    return QFrame::eventFilter(watched, event);
}

void ShortcutBarPopup::keyPressEvent(QKeyEvent* event)
{
    if (!event) {
        QFrame::keyPressEvent(event);
        return;
    }
    if (event->key() == Qt::Key_Escape) {
        hide();
        event->accept();
        return;
    }
    if (event->key() == Qt::Key_S && m_searchEdit && m_searchEdit->text().isEmpty()
        && !m_searchEdit->hasFocus()) {
        hide();
        event->accept();
        return;
    }
    // Typing any printable character immediately focuses the inline fuzzy search input
    if (m_searchEdit && !event->text().isEmpty() && event->text().at(0).isPrint()
        && !(event->modifiers() & (Qt::ControlModifier | Qt::AltModifier | Qt::MetaModifier))) {
        m_searchEdit->setFocus();
        m_searchEdit->insert(event->text());
        event->accept();
        return;
    }
    QFrame::keyPressEvent(event);
}

void ShortcutBarPopup::positionAt(const QPoint& globalPos)
{
    QPoint target(globalPos.x() - width() / 2, globalPos.y() - height() / 2);

    if (const QScreen* screen = QGuiApplication::screenAt(globalPos)) {
        const QRect avail = screen->availableGeometry();
        const int clampedX = std::clamp(
            target.x(),
            avail.left() + 4,
            std::max(avail.left() + 4, avail.right() - width() - 4)
        );
        const int clampedY = std::clamp(
            target.y(),
            avail.top() + 4,
            std::max(avail.top() + 4, avail.bottom() - height() - 4)
        );
        target = QPoint(clampedX, clampedY);
    }

    move(target);
}

}  // namespace Gui
