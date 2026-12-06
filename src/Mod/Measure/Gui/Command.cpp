// SPDX-License-Identifier: LGPL-2.1-or-later

/***************************************************************************
 *   Copyright (c) 2023 David Friedli <david[at]friedli-be.ch>             *
 *                                                                         *
 *   This file is part of FreeCAD.                                         *
 *                                                                         *
 *   FreeCAD is free software: you can redistribute it and/or modify it    *
 *   under the terms of the GNU Lesser General Public License as           *
 *   published by the Free Software Foundation, either version 2.1 of the  *
 *   License, or (at your option) any later version.                       *
 *                                                                         *
 *   FreeCAD is distributed in the hope that it will be useful, but        *
 *   WITHOUT ANY WARRANTY; without even the implied warranty of            *
 *   MERCHANTABILITY or FITNESS FOR A PARTICULAR PURPOSE. See the GNU      *
 *   Lesser General Public License for more details.                       *
 *                                                                         *
 *   You should have received a copy of the GNU Lesser General Public      *
 *   License along with FreeCAD. If not, see                               *
 *   <https://www.gnu.org/licenses/>.                                      *
 *                                                                         *
 **************************************************************************/

#include <algorithm>
#include <vector>

#include <QApplication>

#include <BRepGProp.hxx>
#include <GProp_GProps.hxx>
#include <Inventor/nodes/SoAnnotation.h>
#include <Inventor/nodes/SoCoordinate3.h>
#include <Inventor/nodes/SoDrawStyle.h>
#include <Inventor/nodes/SoLightModel.h>
#include <Inventor/nodes/SoLineSet.h>
#include <Inventor/nodes/SoMaterial.h>
#include <Inventor/nodes/SoSeparator.h>
#include <Inventor/nodes/SoSphere.h>
#include <Inventor/nodes/SoTranslation.h>

#include <App/Application.h>
#include <App/Document.h>
#include <Gui/Application.h>
#include <Gui/Command.h>
#include <Gui/Control.h>
#include <Gui/Document.h>
#include <Gui/MainWindow.h>
#include <Gui/MDIView.h>
#include <Gui/Selection/Selection.h>
#include <Gui/View3DInventor.h>
#include <Gui/View3DInventorViewer.h>
#include <Gui/ViewProviderDocumentObject.h>
#include <Mod/Part/App/PartFeature.h>

#include "TaskMeasure.h"
#include "TaskMassProperties.h"

//===========================================================================
// Std_Measure
// this is the Unified Measurement Facility Measure command
//===========================================================================


DEF_STD_CMD_A(StdCmdMeasure)

StdCmdMeasure::StdCmdMeasure()
    : Command("Std_Measure")
{
    sGroup = "Measure";
    sMenuText = QT_TR_NOOP("&Measure");
    sToolTipText = QT_TR_NOOP("Measures a feature");
    sWhatsThis = "Std_Measure";
    sStatusTip = QT_TR_NOOP("Measures a feature");
    sPixmap = "umf-measurement";
}

void StdCmdMeasure::activated(int iMsg)
{
    Q_UNUSED(iMsg);

    MeasureGui::TaskMeasure* task = new MeasureGui::TaskMeasure();
    task->setDocumentName(this->getDocument()->getName());
    Gui::Control().showDialog(task);
}

bool StdCmdMeasure::isActive()
{
    App::Document* doc = App::GetApplication().getActiveDocument();
    if (!doc || doc->countObjectsOfType<App::GeoFeature>() == 0) {
        return false;
    }

    Gui::MDIView* view = Gui::getMainWindow()->activeWindow();
    if (view && view->isDerivedFrom<Gui::View3DInventor>()) {
        Gui::View3DInventorViewer* viewer = static_cast<Gui::View3DInventor*>(view)->getViewer();
        return !viewer->isEditing();
    }
    return false;
}

void CreateMeasureCommands()
{
    Gui::CommandManager& rcCmdMgr = Gui::Application::Instance->commandManager();

    auto cmd = new StdCmdMeasure();
    cmd->initAction();
    rcCmdMgr.addCommand(cmd);
}

DEF_STD_CMD_A(StdCmdMassProperties)

StdCmdMassProperties::StdCmdMassProperties()
    : Command("Std_MassProperties")
{
    sGroup = "MassProperties";
    sMenuText = QT_TR_NOOP("Mass Properties");
    sToolTipText = QT_TR_NOOP("Calculates mass properties of selected objects");
    sWhatsThis = "Std_MassProperties";
    sStatusTip = sToolTipText;
    sPixmap = "MassPropertiesIcon";
}

void StdCmdMassProperties::activated(int iMsg)
{
    Q_UNUSED(iMsg);

    MassPropertiesGui::TaskMassProperties* task = new MassPropertiesGui::TaskMassProperties();
    task->setDocumentName(this->getDocument()->getName());
    Gui::Control().showDialog(task);
}

bool StdCmdMassProperties::isActive()
{
    App::Document* doc = App::GetApplication().getActiveDocument();
    if (!doc || doc->countObjectsOfType<App::GeoFeature>() == 0) {
        return false;
    }

    Gui::MDIView* view = Gui::getMainWindow()->activeWindow();
    if (view && view->isDerivedFrom<Gui::View3DInventor>()) {
        Gui::View3DInventorViewer* viewer = static_cast<Gui::View3DInventor*>(view)->getViewer();
        return !viewer->isEditing();
    }
    return false;
}

namespace
{

SoSeparator* g_comOverlayRoot = nullptr;
SoGroup* g_comAttachedScene = nullptr;

void removeCenterOfMassGlyph()
{
    if (g_comAttachedScene && g_comOverlayRoot
        && g_comAttachedScene->findChild(g_comOverlayRoot) >= 0) {
        g_comAttachedScene->removeChild(g_comOverlayRoot);
    }
    if (g_comAttachedScene) {
        g_comAttachedScene->unref();
        g_comAttachedScene = nullptr;
    }
    if (g_comOverlayRoot) {
        g_comOverlayRoot->unref();
        g_comOverlayRoot = nullptr;
    }
}

}  // namespace

DEF_STD_CMD_A(StdCmdToggleCenterOfMass)

StdCmdToggleCenterOfMass::StdCmdToggleCenterOfMass()
    : Command("Std_ToggleCenterOfMass")
{
    sGroup = "MassProperties";
    sMenuText = QT_TR_NOOP("Center of Mass");
    sToolTipText = QT_TR_NOOP("Toggle 3D Center-of-Mass crosshair for selected or visible solids");
    sWhatsThis = "Std_ToggleCenterOfMass";
    sStatusTip = sToolTipText;
    sPixmap = "MassPropertiesIcon";
}

void StdCmdToggleCenterOfMass::activated(int iMsg)
{
    Q_UNUSED(iMsg);
    App::Document* doc = App::GetApplication().getActiveDocument();
    auto* view = qobject_cast<Gui::View3DInventor*>(Gui::getMainWindow()->activeWindow());
    if (!doc || !view || !view->getViewer()) {
        removeCenterOfMassGlyph();
        return;
    }
    auto* sceneRoot = dynamic_cast<SoGroup*>(view->getViewer()->getSceneGraph());
    if (!sceneRoot) {
        removeCenterOfMassGlyph();
        return;
    }

    // If already attached to this scene, toggle off; if attached to another scene, clean it up first.
    if (g_comOverlayRoot) {
        const bool sameScene = (g_comAttachedScene == sceneRoot);
        removeCenterOfMassGlyph();
        if (sameScene) {
            return;
        }
    }

    // Collect selected solids, or fall back to all visible top-level Part::Feature solids
    std::vector<const Part::Feature*> targets;
    const auto sels = Gui::Selection().getSelectionEx(doc->getName());
    for (const auto& sel : sels) {
        if (const auto* pf = dynamic_cast<const Part::Feature*>(sel.getObject())) {
            if (!pf->Shape.getValue().IsNull()) {
                targets.push_back(pf);
            }
        }
    }
    if (targets.empty()) {
        Gui::Document* gdoc = Gui::Application::Instance->getDocument(doc);
        for (App::DocumentObject* obj : doc->getObjects()) {
            const auto* pf = dynamic_cast<const Part::Feature*>(obj);
            if (!pf || pf->Shape.getValue().IsNull()) {
                continue;
            }
            if (gdoc) {
                auto* vp = dynamic_cast<Gui::ViewProviderDocumentObject*>(gdoc->getViewProvider(obj));
                if (vp && !vp->isShow()) {
                    continue;
                }
            }
            targets.push_back(pf);
        }
    }

    double weightedMass = 0.0;
    Base::Vector3d weightedSum(0.0, 0.0, 0.0);
    Base::BoundBox3d totalBox;
    for (const Part::Feature* pf : targets) {
        GProp_GProps props;
        BRepGProp::VolumeProperties(pf->Shape.getValue(), props);
        const double vol = props.Mass();
        if (vol <= 1e-9) {
            continue;
        }
        double density = 1.0;
        if (const auto* dProp
            = dynamic_cast<const App::PropertyFloat*>(pf->getPropertyByName("ModernDensityKgM3"))) {
            if (dProp->getValue() > 0.0) {
                density = dProp->getValue();
            }
        }
        const gp_Pnt c = props.CentreOfMass();
        const double w = vol * density;
        weightedMass += w;
        weightedSum += Base::Vector3d(c.X(), c.Y(), c.Z()) * w;
        totalBox.Add(pf->Shape.getBoundingBox());
    }
    if (weightedMass <= 1e-12) {
        return;
    }
    const Base::Vector3d com = weightedSum / weightedMass;
    const float radius = std::max(static_cast<float>(totalBox.CalcDiagonalLength()) * 0.03f, 2.0f);
    const float arm = radius * 3.5f;

    g_comOverlayRoot = new SoSeparator();
    g_comOverlayRoot->ref();
    auto* anno = new SoAnnotation();
    auto* xlate = new SoTranslation();
    xlate->translation.setValue(static_cast<float>(com.x), static_cast<float>(com.y), static_cast<float>(com.z));
    anno->addChild(xlate);

    auto* light = new SoLightModel();
    light->model.setValue(SoLightModel::BASE_COLOR);
    anno->addChild(light);

    auto* sphereMat = new SoMaterial();
    sphereMat->diffuseColor.setValue(SbColor(0.95f, 0.25f, 0.55f));
    anno->addChild(sphereMat);
    auto* sphere = new SoSphere();
    sphere->radius.setValue(radius * 0.55f);
    anno->addChild(sphere);

    auto* style = new SoDrawStyle();
    style->lineWidth.setValue(2.5f);
    anno->addChild(style);

    auto* lineMat = new SoMaterial();
    lineMat->diffuseColor.setValue(SbColor(0.15f, 0.15f, 0.20f));
    anno->addChild(lineMat);

    const SbVec3f crossPts[6] = {
        SbVec3f(-arm, 0.0f, 0.0f), SbVec3f(arm, 0.0f, 0.0f),
        SbVec3f(0.0f, -arm, 0.0f), SbVec3f(0.0f, arm, 0.0f),
        SbVec3f(0.0f, 0.0f, -arm), SbVec3f(0.0f, 0.0f, arm),
    };
    const int32_t counts[3] = {2, 2, 2};
    auto* coords = new SoCoordinate3();
    coords->point.setValues(0, 6, crossPts);
    anno->addChild(coords);
    auto* lines = new SoLineSet();
    lines->numVertices.setValues(0, 3, counts);
    anno->addChild(lines);

    g_comOverlayRoot->addChild(anno);
    g_comAttachedScene = sceneRoot;
    g_comAttachedScene->ref();
    g_comAttachedScene->addChild(g_comOverlayRoot);
}

bool StdCmdToggleCenterOfMass::isActive()
{
    App::Document* doc = App::GetApplication().getActiveDocument();
    if (!doc) {
        return false;
    }
    return qobject_cast<Gui::View3DInventor*>(Gui::getMainWindow()->activeWindow()) != nullptr;
}

void CreateMassPropertiesCommands()
{
    Gui::CommandManager& rcCmdMgr = Gui::Application::Instance->commandManager();

    auto cmd = new StdCmdMassProperties();
    cmd->initAction();
    rcCmdMgr.addCommand(cmd);

    auto comCmd = new StdCmdToggleCenterOfMass();
    comCmd->initAction();
    rcCmdMgr.addCommand(comCmd);
}
