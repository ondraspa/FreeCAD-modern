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

#include <optional>

#include <QObject>
#include <QPointer>

#include <Inventor/sensors/SoFieldSensor.h>
#include <fastsignals/signal.h>

#include <Gui/Selection/Selection.h>
#include <Gui/ViewProvider.h>
#include <Mod/PartDesign/PartDesignGlobal.h>

#include "Instant3DHelper.h"

class QDoubleSpinBox;
class QFrame;
class QLabel;
class QPushButton;
class SoDragger;
class SoSeparator;
class SoSensor;

namespace App
{
class DocumentObject;
class Property;
}  // namespace App

namespace Gui
{
class Document;
class SoLinearDragger;
class SoLinearDraggerContainer;
class View3DInventorViewer;
class ViewProviderDocumentObject;
}  // namespace Gui

namespace PartDesignGui
{

/**
 * Direct-manipulation Instant3D controller for PartDesign features (Pad, Pocket, Fillet, Chamfer).
 *
 * When enabled (ON by default), single-clicking a supported feature or Body shows a live 3D drag
 * arrow and a floating clickable numeric dimension callout badge in the active 3D viewport.
 * Dragging the arrow or clicking the callout updates the feature live inside a single undoable
 * transaction without opening the full Task Panel.
 */
class PartDesignGuiExport Instant3DController: public QObject, public Gui::SelectionObserver
{
    Q_OBJECT

public:
    static void init();
    static void shutdown();
    static Instant3DController* instance();

    static bool isEnabled();
    static void setEnabled(bool enabled);

    bool hasActiveHandle() const;
    const std::optional<Instant3DTarget>& activeTarget() const;
    QWidget* calloutWidget() const;

    /// Apply an exact numeric dimension value inside a single undoable transaction.
    bool applyExactValue(double newValue);

    /// Open inline numeric entry on the floating dimension callout badge.
    void beginInlineEdit();

    /// Re-evaluate current selection and update handle / callout visibility.
    void refreshFromSelection();

    /// Hide and detach any active 3D drag handle and callout widget.
    void clearHandle();

protected:
    bool eventFilter(QObject* watched, QEvent* event) override;
    void onSelectionChanged(const Gui::SelectionChanges& msg) override;

private:
    explicit Instant3DController(QObject* parent = nullptr);
    ~Instant3DController() override;

    void attachToTarget(const Instant3DTarget& target, Gui::View3DInventorViewer* viewer);
    void detachSceneGraph();
    void attachCameraSensors();
    void detachCameraSensors();
    void updateDraggerScaleAndCallout();
    void syncHandleFromFeature();

    void ensureCalloutWidget(Gui::View3DInventorViewer* viewer);
    void destroyCalloutWidget();
    void updateCalloutText(double value);
    void commitInlineEdit();
    void cancelInlineEdit();

    static void dragStartCB(void* data, SoDragger* dragger);
    static void dragMotionCB(void* data, SoDragger* dragger);
    static void dragFinishCB(void* data, SoDragger* dragger);
    static void cameraSensorCB(void* data, SoSensor* sensor);

    void onDragStart();
    void onDragMotion();
    void onDragFinish();

    std::optional<Instant3DTarget> m_target;
    QPointer<Gui::View3DInventorViewer> m_viewer;

    Gui::CoinPtr<SoSeparator> m_overlayRoot;
    Gui::SoLinearDraggerContainer* m_draggerContainer {nullptr};
    Gui::SoLinearDragger* m_dragger {nullptr};

    SoFieldSensor m_cameraHeightSensor;
    SoFieldSensor m_cameraPositionSensor;
    SoFieldSensor m_cameraOrientationSensor;

    QPointer<QFrame> m_callout;
    QPointer<QLabel> m_titleLabel;
    QPointer<QPushButton> m_valueButton;
    QPointer<QDoubleSpinBox> m_valueSpinBox;
    bool m_inlineEditing {false};

    bool m_dragging {false};
    bool m_dragChanged {false};
    bool m_transactionOpen {false};
    double m_dragInitialValue {0.0};

    fastsignals::scoped_connection m_connInEdit;
    fastsignals::scoped_connection m_connResetEdit;
    fastsignals::scoped_connection m_connDeleteDoc;
    fastsignals::scoped_connection m_connDeletedObj;
    fastsignals::scoped_connection m_connChangedObj;
};

}  // namespace PartDesignGui
