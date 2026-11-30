/***************************************************************************
 *   Copyright (c) 2009 Jürgen Riegel <juergen.riegel@web.de>              *
 *                                                                         *
 *   This file is part of the FreeCAD CAx development system.              *
 *                                                                         *
 *   This library is free software; you can redistribute it and/or         *
 *   modify it under the terms of the GNU Library General Public           *
 *   License as published by the Free Software Foundation; either          *
 *   version 2 of the License, or (at your option) any later version.      *
 *                                                                         *
 *   This library  is distributed in the hope that it will be useful,      *
 *   but WITHOUT ANY WARRANTY; without even the implied warranty of        *
 *   MERCHANTABILITY or FITNESS FOR A PARTICULAR PURPOSE.  See the         *
 *   GNU Library General Public License for more details.                  *
 *                                                                         *
 *   You should have received a copy of the GNU Library General Public     *
 *   License along with this library; see the file COPYING.LIB. If not,    *
 *   write to the Free Software Foundation, Inc., 59 Temple Place,         *
 *   Suite 330, Boston, MA  02111-1307, USA                                *
 *                                                                         *
 ***************************************************************************/

#include <algorithm>

#include <QEvent>
#include <QGridLayout>
#include <QShowEvent>
#include <QSplitter>

#include <App/Application.h>
#include <Base/Parameter.h>

#include "ComboView.h"
#include "PropertyView.h"
#include "Tree.h"


using namespace Gui;
using namespace Gui::DockWnd;


/* TRANSLATOR Gui::DockWnd::ComboView */

ComboView::ComboView(Gui::Document* pcDocument, QWidget* parent)
    : DockWindow(pcDocument, parent)
{
    auto pLayout = new QGridLayout(this);
    pLayout->setSpacing(0);
    pLayout->setContentsMargins(0, 0, 0, 0);

    // splitter between FeatureManager tree and Property inspector table
    m_splitter = new QSplitter(this);
    m_splitter->setObjectName(QStringLiteral("comboViewSplitter"));
    m_splitter->setOrientation(Qt::Vertical);
    m_splitter->setChildrenCollapsible(false);
    pLayout->addWidget(m_splitter, 0, 0);

    tree = new TreePanel("ComboView", this);
    m_splitter->addWidget(tree);

    // property view
    prop = new PropertyView(this);
    m_splitter->addWidget(prop);
    m_splitter->setStretchFactor(0, 3);
    m_splitter->setStretchFactor(1, 2);

    connect(m_splitter, &QSplitter::splitterMoved, this, [this]() {
        if (prop && prop->isVisible() && prop->height() >= 80) {
            m_savedPropertyHeight = prop->height();
        }
    });
    connect(
        prop,
        &PropertyView::hasDisplayedPropertiesChanged,
        this,
        &ComboView::updatePropertyPanelVisibility
    );

    auto hMainWin = App::GetApplication().GetParameterGroupByPath(
        "User parameter:BaseApp/Preferences/MainWindow"
    );
    m_connParam = App::GetApplication().GetUserParameter().signalParamChanged.connect(
        [this, hMainWin](ParameterGrp* param, ParameterGrp::ParamType, const char* name, const char*) {
            if (param == hMainWin && name
                && (std::string(name) == "AutoHideEmptyPropertyView"
                    || std::string(name) == "UseCommandRibbon")) {
                loadAutoHidePreference();
            }
        }
    );

    loadAutoHidePreference();
}

ComboView::~ComboView() = default;

void ComboView::showEvent(QShowEvent* event)
{
    DockWindow::showEvent(event);
    if (prop && m_autoHideEmptyProperties) {
        prop->attachSelection();
        prop->onTimer();
        updatePropertyPanelVisibility(prop->hasDisplayedProperties());
    }
}

void ComboView::loadAutoHidePreference()
{
    auto hMainWin = App::GetApplication().GetParameterGroupByPath(
        "User parameter:BaseApp/Preferences/MainWindow"
    );
    const bool modernUi = hMainWin->GetBool("UseCommandRibbon", true);
    m_autoHideEmptyProperties = hMainWin->GetBool("AutoHideEmptyPropertyView", modernUi);

    if (prop) {
        prop->setKeepSelectionAttachedWhenHidden(m_autoHideEmptyProperties);
        if (m_autoHideEmptyProperties) {
            prop->attachSelection();
            updatePropertyPanelVisibility(prop->hasDisplayedProperties());
        }
        else {
            prop->show();
        }
    }
}

void ComboView::updatePropertyPanelVisibility(bool hasProperties)
{
    if (!prop || !m_splitter) {
        return;
    }
    if (!m_autoHideEmptyProperties) {
        prop->show();
        return;
    }

    if (!hasProperties) {
        if (prop->isVisible() && prop->height() >= 80) {
            m_savedPropertyHeight = prop->height();
        }
        prop->hide();
        return;
    }

    const bool wasHidden = !prop->isVisible();
    prop->show();
    if (wasHidden) {
        const int totalHeight = std::max(m_splitter->height(), height());
        if (totalHeight > 180) {
            int propHeight = m_savedPropertyHeight > 80
                ? m_savedPropertyHeight
                : static_cast<int>(totalHeight * 0.40);
            propHeight = std::clamp(propHeight, 120, std::max(120, totalHeight - 120));
            m_splitter->setSizes({totalHeight - propHeight, propHeight});
        }
    }
}

#include "moc_ComboView.cpp"
