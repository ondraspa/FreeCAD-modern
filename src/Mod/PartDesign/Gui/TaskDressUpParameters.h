// SPDX-License-Identifier: LGPL-2.1-or-later

/***************************************************************************
 *   Copyright (c) 2012 Jan Rheinländer                                    *
 *                                   <jrheinlaender@users.sourceforge.net> *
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

#pragma once

#include <Gui/DocumentObserver.h>
#include <Gui/TaskView/TaskView.h>
#include <Mod/PartDesign/App/FeatureDressUp.h>

#include "TaskFeatureParameters.h"
#include "ViewProviderDressUp.h"


class QAction;
class QCheckBox;
class QFrame;
class QLabel;
class QListWidget;
class QListWidgetItem;
class QPushButton;
class SoGroup;
class SoSeparator;
class TopoDS_Shape;

namespace Part
{
class Feature;
}

namespace PartDesignGui
{

class TaskDressUpParameters: public TaskFeatureParameters, public Gui::SelectionObserver
{
    Q_OBJECT

public:
    TaskDressUpParameters(
        ViewProviderDressUp* DressUpView,
        bool selectEdges,
        bool selectFaces,
        bool selectSolids = false,
        bool solidNoSubShapes = true,
        QWidget* parent = nullptr
    );
    ~TaskDressUpParameters() override;

    const std::vector<std::string> getReferences() const;
    Part::Feature* getBase() const;

    void setupTransaction();

    int getTransactionID() const
    {
        return transactionID;
    }

    void setSelectionGate();

    bool event(QEvent* event) override;

protected Q_SLOTS:
    void onButtonRefSel(const bool checked);
    void doubleClicked(QListWidgetItem* item);
    void setSelection(QListWidgetItem* current);
    void itemClickedTimeout();
    virtual void onRefDeleted() = 0;
    void createDeleteAction(QListWidget* parentList);
    void createAddAllEdgesAction(QListWidget* parentList);
    void setupSolidWorksHelpers(QListWidget* parentList);
    void highlightMissingReferences(QListWidget* parentList);
    void removeMissingReferences(QListWidget* parentList);

protected:
    bool eventFilter(QObject* watched, QEvent* event) override;
    void referenceSelected(const Gui::SelectionChanges& msg, QListWidget* widget);
    std::vector<std::string> collectTangentEdgeChain(
        const Part::TopoShape& topoShape,
        const std::string& seedEdgeName
    ) const;
    bool wasDoubleClicked = false;
    void keyPressEvent(QKeyEvent* ke) override;
    void hideOnError();
    void addAllEdges(QListWidget* listWidget);
    void deleteRef(QListWidget* listWidget);
    void updateFeature(PartDesign::DressUp* pcDressUp, const std::vector<std::string>& refs);

    /// Convert individual face/edges selection to solid selection
    void convertSelectionToSolids(QListWidget* widget, bool edgesEnabled, bool facesEnabled);
    void convertSelectionToSolids(
        std::vector<std::string>& refs,
        bool edgesEnabled,
        bool facesEnabled
    ) const;

    /// Selects ALL faces/edges from any selected solids
    void convertSelectionToElements(QListWidget* widget, bool edgesEnabled, bool facesEnabled);
    void convertSelectionToElements(
        std::vector<std::string>& refs,
        bool edgesEnabled,
        bool facesEnabled
    ) const;

protected:
    enum selectionModes
    {
        none,
        refSel,
        plane,
        line
    };
    void setSelectionMode(selectionModes mode);
    virtual void setButtons(const selectionModes mode) = 0;
    virtual void applySuggestedSize(double maxSize)
    {
        Q_UNUSED(maxSize);
    }
    static void removeItemFromListWidget(QListWidget* widget, const char* itemstr);

    ViewProviderDressUp* getDressUpView() const;

public:
    struct SafetyNetResult
    {
        bool failed {false};
        double requestedSize {0.0};
        double maxValidSize {0.0};
        std::vector<std::string> failingEdges;
    };

    /// Pure OCCT diagnostic probe: isolates failing edges and binary-searches max valid radius/size (<= 8 probes).
    static SafetyNetResult probeDressUpSafetyNet(
        const TopoDS_Shape& baseShape,
        const std::vector<std::string>& edgeNames,
        double requestedSize,
        bool isChamfer
    );

private:
    void tryAddSelection(const std::string& doc, const std::string& obj, const std::string& sub);
    void setDressUpVisibility(bool visible);
    void updateSafetyNetBanner();
    void highlightFailingEdgesIn3D(
        const TopoDS_Shape& baseShape,
        const std::vector<std::string>& failingEdges
    );
    void clearFailingEdgeOverlay();
    void dropFailingEdges();

protected:
    QWidget* proxy;
    QAction* deleteAction;
    QAction* addAllEdgesAction;
    QCheckBox* tangentPropagationCheck {nullptr};
    QPushButton* removeMissingButton {nullptr};
    QListWidget* trackedListWidget {nullptr};
    QFrame* safetyNetBanner {nullptr};
    QLabel* safetyNetLabel {nullptr};
    QPushButton* safetyNetUseMaxBtn {nullptr};
    QPushButton* safetyNetDropBtn {nullptr};
    double lastSuggestedMaxSize {0.0};
    std::vector<std::string> lastFailingEdges;

    /// Allow face selection
    bool allowFaces;
    /// Allow edge selection
    bool allowEdges;
    /// Allow solid selection, will only take effect if a face is selected and allowFaces == false
    /// or a edge is selected and allowEdges == false
    bool allowSolids;
    /// Removes faces/edges that were previously selected when selecting a solid to avoid duplicates
    bool solidNoSubShapes;
    selectionModes selectionMode;
    int transactionID;

    static QString stopSelectionLabel();
    static QString startSelectionLabel();

private:
    Gui::WeakPtrT<ViewProviderDressUp> DressUpView;

    Gui::ViewProvider* previouslyShownViewProvider {nullptr};
    class SoSeparator* failingEdgeOverlay {nullptr};
    class SoGroup* failingEdgeHost {nullptr};
};

/// simulation dialog for the TaskView
class TaskDlgDressUpParameters: public TaskDlgFeatureParameters
{
    Q_OBJECT

public:
    explicit TaskDlgDressUpParameters(ViewProviderDressUp* DressUpView);
    ~TaskDlgDressUpParameters() override;

public:
    /// is called by the framework if the dialog is accepted (Ok)
    bool accept() override;
    bool reject() override;

protected:
    TaskDressUpParameters* parameter;
};

}  // namespace PartDesignGui
