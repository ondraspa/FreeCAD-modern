# SPDX-License-Identifier: LGPL-2.1-or-later
# SPDX-FileCopyrightText: 2023 Ondsel
# SPDX-FileNotice: Part of the FreeCAD project.

################################################################################
#                                                                              #
#   FreeCAD is free software: you can redistribute it and/or modify            #
#   it under the terms of the GNU Lesser General Public License as             #
#   published by the Free Software Foundation, either version 2.1              #
#   of the License, or (at your option) any later version.                     #
#                                                                              #
#   FreeCAD is distributed in the hope that it will be useful,                 #
#   but WITHOUT ANY WARRANTY; without even the implied warranty                #
#   of MERCHANTABILITY or FITNESS FOR A PARTICULAR PURPOSE.                    #
#   See the GNU Lesser General Public License for more details.                #
#                                                                              #
#   You should have received a copy of the GNU Lesser General Public           #
#   License along with FreeCAD. If not, see https://www.gnu.org/licenses       #
#                                                                              #
################################################################################

import math
import re
import os
import FreeCAD as App

from pivy import coin
from Part import LineSegment, Compound, Precision

from PySide.QtCore import QT_TRANSLATE_NOOP

if App.GuiUp:
    import FreeCADGui as Gui
    from PySide import QtCore, QtGui, QtWidgets
    from PySide.QtWidgets import QPushButton, QMenu

import UtilsAssembly
import Preferences

__title__ = "Assembly Command Create Exploded View"
__author__ = "Ondsel"
__url__ = "https://www.freecad.org"


class CommandCreateView:
    def __init__(self):
        pass

    def GetResources(self):
        return {
            "Pixmap": "Assembly_ExplodedView",
            "MenuText": QT_TRANSLATE_NOOP("Assembly_CreateView", "Exploded View"),
            "Accel": "E",
            "ToolTip": QT_TRANSLATE_NOOP(
                "Assembly_CreateView",
                "Creates an exploded view of the current assembly",
            ),
            "CmdType": "ForEdit",
        }

    def IsActive(self):
        return (
            UtilsAssembly.isAssemblyCommandActive()
            and UtilsAssembly.assembly_has_at_least_n_parts(2)
        )

    def Activated(self):
        assembly = UtilsAssembly.activeAssembly()
        if not assembly:
            return

        Gui.addModule("CommandCreateView")  # NOLINT
        Gui.doCommand("panel = CommandCreateView.TaskAssemblyCreateView()")
        self.panel = Gui.doCommandEval("panel")
        Gui.doCommandGui("dialog = Gui.Control.showDialog(panel)")
        dialog = Gui.doCommandEval("dialog")
        if dialog is not None:
            dialog.setAutoCloseOnDeletedDocument(True)
            dialog.setDocumentName(App.ActiveDocument.Name)


######### Exploded View Object ###########
class ExplodedView:
    def __init__(self, expView):
        expView.Proxy = self
        expView.addExtension("App::GroupExtensionPython")

        self.stepsChangedCallback = None

    def onDocumentRestored(self, expView):
        self.migrationScript(expView)

    def migrationScript(self, expView):
        if hasattr(expView, "Moves"):
            expView.addExtension("App::GroupExtensionPython")
            expView.Group = expView.Moves
            expView.removeProperty("Moves")

    def dumps(self):
        return None

    def loads(self, state):
        return None

    def onChanged(self, viewObj, prop):
        if prop == "Group" and hasattr(self, "stepsChangedCallback"):
            if self.stepsChangedCallback is not None:
                self.stepsChangedCallback()

    def setMovesChangedCallback(self, callback):
        self.stepsChangedCallback = callback

    def execute(self, fp):
        """Do something when doing a recomputation, this method is mandatory"""
        # App.Console.PrintMessage("Recompute Python Box feature\n")
        pass

    def applyMoves(self, viewObj, com=None, size=None):
        positions = []  # [[p1start, p1end], [p2start, p2end], ...]
        if com is None:
            com, size = UtilsAssembly.getComAndSize(self.getAssembly(viewObj))
        for move in viewObj.Group:
            positions = positions + move.Proxy.applyStep(move, com, size)

        return positions

    def explodeTemporarily(self, viewObj):
        self.initialPlcs = UtilsAssembly.saveAssemblyPartsPlacements(self.getAssembly(viewObj))
        self.applyMoves(viewObj)
        for move in viewObj.Group:
            move.Visibility = True

    def getAssembly(self, viewObj):
        for obj in viewObj.InList:
            if obj.isDerivedFrom("Assembly::AssemblyObject"):
                return obj
        return None

    def _createSafeLine(self, start, end):
        """Creates a LineSegment shape only if points are not coincident."""
        from Part import Precision

        if (start - end).Length > Precision.confusion():
            return LineSegment(start, end).toShape()
        return None

    def saveAssemblyAndExplode(self, viewObj):
        self.initialPlcs = UtilsAssembly.saveAssemblyPartsPlacements(self.getAssembly(viewObj))

        self.positions = self.applyMoves(viewObj)

        lines = []

        for startPos, endPos in self.positions:
            line = self._createSafeLine(startPos, endPos)
            if line:
                lines.append(line)
        if lines:
            return Compound(lines)

        return None

    def restoreAssembly(self, viewObj):
        if self.initialPlcs is None:
            return

        UtilsAssembly.restoreAssemblyPartsPlacements(self.getAssembly(viewObj), self.initialPlcs)

        for move in viewObj.Group:
            move.Visibility = False

    def _calculateExplodedPlacements(self, viewObj):
        """
        Internal helper to calculate final placements for an exploded view without
        applying them.
        Returns:
            - A dictionary mapping {part_object: final_placement}.
            - A list of [start_pos, end_pos] for explosion lines.
        """
        final_placements = {}
        line_positions = []
        factor = 1

        assembly = self.getAssembly(viewObj)
        # Get a snapshot of the assembly's current, un-exploded state
        calculated_placements = UtilsAssembly.saveAssemblyPartsPlacements(assembly)

        com, size = UtilsAssembly.getComAndSize(assembly)

        for move in viewObj.Group:
            if not UtilsAssembly.isRefValid(move.References, 1):
                continue

            if move.MoveType == "Radial":
                distance = move.MovementTransform.Base.Length
                factor = 4 * distance / size

            subs = move.References[1]
            for sub in subs:
                ref = [move.References[0], [sub]]
                obj = UtilsAssembly.getObject(ref)
                if not obj or not hasattr(obj, "Placement"):
                    continue

                # Use the placement from our calculation dictionary, which tracks
                # changes from previous steps.
                current_placement = calculated_placements.get(obj.Name, obj.Placement)

                # Apply previous moves to the original bounding box center.
                start_pos = (current_placement * obj.Placement.inverse()).multVec(
                    obj.Shape.BoundBox.Center
                )

                if move.MoveType == "Radial":
                    obj_com, obj_size = UtilsAssembly.getComAndSize(obj)
                    init_vec = obj_com - com
                    new_base = current_placement.Base + init_vec * factor
                    new_placement = App.Placement(new_base, current_placement.Rotation)
                else:
                    new_placement = move.MovementTransform * current_placement

                # Store the newly calculated placement for this part
                calculated_placements[obj.Name] = new_placement
                final_placements[obj] = new_placement

                # To find the end_pos, calculate the transformation that takes the part
                # from its current_placement to its new_placement...
                delta_transform = new_placement * current_placement.inverse()
                # ...and apply that same transformation to the start_pos.
                end_pos = delta_transform.multVec(start_pos)
                line_positions.append([start_pos, end_pos])

        return final_placements, line_positions

    def getExplodedShape(self, viewObj):
        """
        Generates a compound shape of the exploded assembly in memory
        without modifying the document. Returns a single Part.Compound.
        """
        final_placements, line_positions = self._calculateExplodedPlacements(viewObj)

        exploded_shapes = []

        # We need to include ALL parts of the assembly, not just the moved ones.
        assembly = self.getAssembly(viewObj)
        all_parts = UtilsAssembly.getMovablePartsWithin(assembly, True)
        visible_parts = [
            part for part in all_parts if hasattr(part, "Visibility") and part.Visibility
        ]

        for part in visible_parts:
            # Get the shape. It's crucial to use .copy()
            shape_copy = part.Shape.copy()

            # If the part was moved, use its calculated final placement.
            # Otherwise, use its current placement from the document.
            final_plc = final_placements.get(part, part.Placement)

            shape_copy.Placement = final_plc
            exploded_shapes.append(shape_copy)

        # Add shapes for the explosion lines
        for start_pos, end_pos in line_positions:
            line = self._createSafeLine(start_pos, end_pos)
            if line:
                exploded_shapes.append(line)

        if exploded_shapes:
            return Compound(exploded_shapes)

        return None


class ViewProviderExplodedView:
    def __init__(self, vobj):
        """Set this object to the proxy object of the actual view provider"""
        vobj.Proxy = self

    def attach(self, vobj):
        """Setup the scene sub-graph of the view provider, this method is mandatory"""
        self.app_obj = vobj.Object

        self.display_mode = coin.SoType.fromName("SoFCSelection").createInstance()

        vobj.addDisplayMode(self.display_mode, "Wireframe")

    def updateData(self, joint, prop):
        """If a property of the handled feature has changed we have the chance to handle this here"""
        # joint is the handled feature, prop is the name of the property that has changed
        pass

    def getDisplayModes(self, obj):
        """Return a list of display modes."""
        return ["Wireframe"]

    def getDefaultDisplayMode(self):
        """Return the name of the default display mode. It must be defined in getDisplayModes."""
        return "Wireframe"

    def onChanged(self, vp, prop):
        """Here we can do something when a single property got changed"""
        # App.Console.PrintMessage("Change property: " + str(prop) + "\n")
        pass

    def getIcon(self):
        return ":/icons/Assembly_ExplodedView.svg"

    def dumps(self):
        """When saving the document this object gets stored using Python's json module.\
                Since we have some un-serializable parts here -- the Coin stuff -- we must define this method\
                to return a tuple of all serializable objects or None."""
        return None

    def loads(self, state):
        """When restoring the serialized object from document we have the chance to set some internals here.\
                Since no data were serialized nothing needs to be done here."""
        return None

    def claimChildren(self):
        return self.app_obj.Group

    def doubleClicked(self, vobj):
        # Issue #32494: re-opening while a task is live re-applies explosion moves
        # and openCommand may commit the create/edit transaction into the assembly.
        if Gui.Control.activeDialog():
            return True

        assembly = vobj.Object.Proxy.getAssembly(vobj.Object)

        if assembly is None:
            return False

        if UtilsAssembly.activeAssembly() != assembly:
            Gui.ActiveDocument.setEdit(assembly)

        panel = TaskAssemblyCreateView(vobj.Object)
        dialog = Gui.Control.showDialog(panel)
        if dialog is not None:
            dialog.setAutoCloseOnDeletedDocument(True)
            dialog.setDocumentName(App.ActiveDocument.Name)

        return True

    def onDelete(self, vobj, subelements):
        for obj in self.claimChildren():
            obj.Document.removeObject(obj.Name)
        return True


######### Exploded View Move #########
ExplodedViewStepTypes = [
    "Normal",
    "Radial",
]

# SoTransformDragger stores its position in an SbVec3f.
SINGLE_PRECISION_EPSILON = 2**-23


def setMovementDistance(move, distance, direction=None):
    """Set a move's translation length while preserving its direction and rotation."""
    transform = App.Placement(move.MovementTransform)
    base = transform.Base

    if base.Length > 0:
        direction = App.Vector(base)
    elif direction is not None and direction.Length > 0:
        direction = App.Vector(direction)
    elif move.MoveType == "Radial":
        # Radial moves only use the vector length, not its direction.
        direction = App.Vector(1, 0, 0)
    else:
        return None

    direction.normalize()
    transform.Base = direction * max(0.0, distance)
    move.MovementTransform = transform
    return direction


def movementEditMode(move):
    if move.MoveType == "Radial":
        return "Distance"
    if isPureRotationMovement(move.MovementTransform):
        return "Angle"
    return "Distance"


def movementLabel(move):
    """Return a translated label describing a newly created move."""
    if move.MoveType == "Radial":
        return QtWidgets.QApplication.translate("Assembly", "Radial Translation")

    transform = move.MovementTransform
    if isPureRotationMovement(transform):
        movement = QtWidgets.QApplication.translate("Assembly", "Rotation")
        vector = App.Vector(transform.Rotation.Axis)
    else:
        movement = QtWidgets.QApplication.translate("Assembly", "Translation")
        vector = App.Vector(transform.Base)

    tolerance = max(
        Precision.confusion(),
        4 * SINGLE_PRECISION_EPSILON * vector.Length,
    )
    axes = "".join(
        axis
        for axis, component in zip("XYZ", (vector.x, vector.y, vector.z))
        if abs(component) > tolerance
    )
    return movement + axes


def isPureRotationMovement(transform):
    """Return True when a placement is a rotation without translation along its axis."""
    rotation = transform.Rotation
    if rotation.Angle <= Precision.angular():
        return False

    axis = App.Vector(rotation.Axis)
    if axis.Length <= Precision.confusion():
        return False
    axis.normalize()

    # A pure rotation around an arbitrary center usually has a non-zero Base
    # term (center - R * center). The meaningful test is whether the transform
    # also translates along the rotation axis. If it does, it is a screw/mixed
    # movement, so the distance editor is more appropriate.
    translation = App.Vector(transform.Base)
    return abs(translation.dot(axis)) <= Precision.confusion()


def draggerTranslationTolerance(initialPlacement, currentPlacement):
    """Tolerance for translation noise from the dragger's single-precision position."""
    coordinateScale = max(
        abs(initialPlacement.Base.x),
        abs(initialPlacement.Base.y),
        abs(initialPlacement.Base.z),
        abs(currentPlacement.Base.x),
        abs(currentPlacement.Base.y),
        abs(currentPlacement.Base.z),
        1.0,
    )
    return max(
        Precision.confusion(),
        4 * SINGLE_PRECISION_EPSILON * coordinateScale,
    )


def rotationCenterFromTransform(transform):
    """Return a point on the axis of a rotation transform."""
    angle = transform.Rotation.Angle
    if angle <= Precision.angular():
        return App.Vector()

    axis = App.Vector(transform.Rotation.Axis)
    axis.normalize()
    translation = App.Vector(transform.Base)
    perpendicular = translation - axis * translation.dot(axis)
    cotangent = 1.0 / math.tan(angle / 2.0)
    return (perpendicular + axis.cross(perpendicular) * cotangent) * 0.5


def placementIsIdentity(transform):
    return (
        transform.Base.Length <= Precision.confusion()
        and transform.Rotation.Angle <= Precision.angular()
    )


def moveObjectsAndReferences(move):
    if not hasattr(move, "References"):
        return [], []
    if not UtilsAssembly.isRefValid(move.References, 1):
        return [], []

    objs = []
    refs = []
    for sub in move.References[1]:
        ref = [move.References[0], [sub]]
        obj = UtilsAssembly.getObject(ref)
        if obj is None or not hasattr(obj, "Placement"):
            continue
        objs.append(obj)
        refs.append(ref)
    return objs, refs


def setMovementAngle(move, angle):
    """Set a move's rotation angle while preserving its axis and center."""
    transform = App.Placement(move.MovementTransform)
    if not isPureRotationMovement(transform):
        return False

    axis = App.Vector(transform.Rotation.Axis)
    if axis.Length <= Precision.confusion():
        return False
    axis.normalize()

    center = rotationCenterFromTransform(transform)
    rotation = App.Rotation(axis, angle)
    pivot = App.Placement(center, App.Rotation())
    move.MovementTransform = App.Placement(center, rotation) * pivot.inverse()
    return True


class ExplodedViewStep:
    def __init__(self, evStep, type_index=0):
        evStep.Proxy = self

        self.createProperties(evStep)

        evStep.MoveType = ExplodedViewStepTypes  # sets the list
        evStep.MoveType = ExplodedViewStepTypes[type_index]  # set the initial value

    def onDocumentRestored(self, evStep):
        self.createProperties(evStep)

    def createProperties(self, evStep):
        self.migrationScript(evStep)

        if not hasattr(evStep, "References"):
            evStep.addProperty(
                "App::PropertyXLinkSubHidden",
                "References",
                "Exploded Move",
                QT_TRANSLATE_NOOP("App::Property", "The objects moved by the move"),
                locked=True,
            )

        if not hasattr(evStep, "MovementTransform"):
            evStep.addProperty(
                "App::PropertyPlacement",
                "MovementTransform",
                "Exploded Move",
                QT_TRANSLATE_NOOP(
                    "App::Property",
                    "This is the movement of the move. The end placement is the result of the start placement * this placement.",
                ),
                locked=True,
            )

        if not hasattr(evStep, "MoveType"):
            evStep.addProperty(
                "App::PropertyEnumeration",
                "MoveType",
                "Exploded Move",
                QT_TRANSLATE_NOOP("App::Property", "The type of the move"),
                locked=True,
            )

    def migrationScript(self, evStep):
        if hasattr(evStep, "Parts"):
            objNames = evStep.ObjNames
            parts = evStep.Parts

            evStep.removeProperty("ObjNames")
            evStep.removeProperty("Parts")

            evStep.addProperty(
                "App::PropertyXLinkSubHidden",
                "References",
                "Exploded Move",
                QT_TRANSLATE_NOOP("App::Property", "The objects moved by the move"),
                locked=True,
            )

            rootObj = None
            paths = []

            for objName, part in zip(objNames, parts):
                # now we need to get the 'selection-root-obj' and the global path
                obj = UtilsAssembly.getObjectInPart(objName, part)
                rootObj, path = UtilsAssembly.getRootPath(obj, part)
                if rootObj is None:
                    continue
                paths.append(path)
                # Note: all the parts should have the same rootObj.

            evStep.References = [rootObj, paths]

    def dumps(self):
        return None

    def loads(self, state):
        return None

    def onChanged(self, evStep, prop):
        """Do something when a property has changed"""
        pass

    def execute(self, fp):
        """Do something when doing a recomputation, this method is mandatory"""
        # App.Console.PrintMessage("Recompute Python Box feature\n")
        pass

    def applyStep(self, move, com=App.Vector(), size=100):
        if not UtilsAssembly.isRefValid(move.References, 1):
            return

        positions = []
        if move.MoveType == "Radial":
            distance = move.MovementTransform.Base.Length
            factor = 4 * distance / size

        subs = move.References[1]
        for sub in subs:
            ref = [move.References[0], [sub]]
            obj = UtilsAssembly.getObject(ref)
            if not obj:
                continue

            if move.ViewObject:
                startPos = UtilsAssembly.getCenterOfBoundingBox([obj], [ref])

            if move.MoveType == "Radial":
                objCom, objSize = UtilsAssembly.getComAndSize(obj)
                init_vec = objCom - com
                obj.Placement.Base = obj.Placement.Base + init_vec * factor
            else:
                obj.Placement = move.MovementTransform * obj.Placement

            if move.ViewObject:
                endPos = UtilsAssembly.getCenterOfBoundingBox([obj], [ref])
                positions.append([startPos, endPos])
            obj.purgeTouched()

        if move.ViewObject:
            move.ViewObject.Proxy.redrawLines(move, positions)

        return positions


class ViewProviderExplodedViewStep:
    def __init__(self, vobj):
        """Set this object to the proxy object of the actual view provider"""
        vobj.Proxy = self

    def attach(self, vobj):
        """Setup the scene sub-graph of the view provider, this method is mandatory"""
        self.app_obj = vobj.Object

        pref = Preferences.preferences()

        self.line_thickness = pref.GetInt("StepLineThickness", 3)

        param_step_line_color = pref.GetUnsigned("StepLineColor", 0xCC333300)
        self.so_color = coin.SoBaseColor()
        self.so_color.rgb.setValue(UtilsAssembly.color_from_unsigned(param_step_line_color))

        self.draw_style = coin.SoDrawStyle()
        self.draw_style.style = coin.SoDrawStyle.LINES
        self.draw_style.lineWidth = self.line_thickness
        self.draw_style.linePattern = 0xF0F0  # Dashed line pattern

        # Create a separator to hold all dashed lines
        self.lineSetGroup = coin.SoSeparator()

        self.display_mode = coin.SoType.fromName("SoFCSelection").createInstance()
        self.display_mode.addChild(self.lineSetGroup)  # Add the group to the display mode
        vobj.addDisplayMode(self.display_mode, "Wireframe")

    def updateData(self, stepObj, prop):
        """If a property of the handled feature has changed we have the chance to handle this here"""
        # stepObj is the handled feature, prop is the name of the property that has changed
        pass

    def redrawLines(self, stepObj, positions):
        # Clear existing lines
        self.lineSetGroup.removeAllChildren()

        for startPos, endPos in positions:
            # Create the line
            line = coin.SoLineSet()
            line.numVertices.setValue(2)
            coords = coin.SoCoordinate3()
            coords.point.setValues(0, [startPos, endPos])

            # Create separator for this line to apply the style
            line_sep = coin.SoSeparator()
            line_sep.addChild(self.draw_style)
            line_sep.addChild(self.so_color)
            line_sep.addChild(coords)
            line_sep.addChild(line)

            # Add to the group
            self.lineSetGroup.addChild(line_sep)

    def getDisplayModes(self, obj):
        """Return a list of display modes."""
        modes = []
        modes.append("Wireframe")
        return modes

    def getDefaultDisplayMode(self):
        """Return the name of the default display mode. It must be defined in getDisplayModes."""
        return "Wireframe"

    def onChanged(self, vp, prop):
        """Here we can do something when a single property got changed"""
        # App.Console.PrintMessage("Change property: " + str(prop) + "\n")
        pass

    def getIcon(self):
        return ":/icons/button_add_all.svg"

    def dumps(self):
        """When saving the document this object gets stored using Python's json module.\
                Since we have some un-serializable parts here -- the Coin stuff -- we must define this method\
                to return a tuple of all serializable objects or None."""
        return None

    def loads(self, state):
        """When restoring the serialized object from document we have the chance to set some internals here.\
                Since no data were serialized nothing needs to be done here."""
        return None


class ExplodedViewSelGate:
    def __init__(self, assembly, viewObj):
        self.assembly = assembly
        self.viewObj = viewObj

    def allow(self, doc, obj, sub):
        comp, new_sub = UtilsAssembly.getComponentReference(self.assembly, obj, sub)
        if comp:
            # Objects within the assembly.
            return True

        if obj in self.viewObj.Group:
            # Enable selection of steps object
            return True

        return False


######### Create Exploded View Task ###########
class TaskAssemblyCreateView(QtCore.QObject):
    def __init__(self, viewObj=None):
        super().__init__()

        self.form = Gui.PySideUic.loadUi(":/panels/TaskAssemblyCreateView.ui")
        self.form.stepList.installEventFilter(self)
        self.form.stepList.itemClicked.connect(self.onItemClicked)
        self.form.stepList.setContextMenuPolicy(QtCore.Qt.CustomContextMenu)
        self.form.stepList.customContextMenuRequested.connect(self.onStepContextMenu)

        view = Gui.activeDocument().activeView()

        self.assembly = UtilsAssembly.activeAssembly()
        self.assembly.ViewObject.EnableMovement = False
        self.com, self.size = UtilsAssembly.getComAndSize(self.assembly)
        self.asmDragger = self.assembly.ViewObject.getDragger()
        self.cbFin = view.addDraggerCallback(
            self.asmDragger, "addFinishCallback", self.draggerFinished
        )
        self.cbMov = view.addDraggerCallback(
            self.asmDragger, "addMotionCallback", self.draggerMoved
        )

        Gui.Selection.clearSelection()

        self.form.btnAlignDragger.setMenu(QMenu(self.form.btnAlignDragger))
        actionAlignTo = self.form.btnAlignDragger.menu().addAction("Align to...")
        actionAlignToCenter = self.form.btnAlignDragger.menu().addAction("Align to part center")
        actionAlignToOrigin = self.form.btnAlignDragger.menu().addAction("Align to part origin")

        # Connect actions to the respective functions
        actionAlignTo.triggered.connect(self.onAlignTo)
        actionAlignToCenter.triggered.connect(self.onAlignToCenter)
        actionAlignToOrigin.triggered.connect(self.onAlignToPartOrigin)

        self.form.btnAlignDragger.setEnabled(False)
        self.form.btnAlignDragger.setText("Select a part")
        self.form.btnRadialExplosion.clicked.connect(self.onRadialClicked)

        pref = Preferences.preferences()
        self.form.CheckBox_PartsAsSingleSolid.setChecked(pref.GetBool("PartsAsSingleSolid", True))

        self.initialPlcs = UtilsAssembly.saveAssemblyPartsPlacements(self.assembly)
        self.moveSpinboxes = {}
        self.moveDirections = {}
        self.selectedRefs = []
        self.selectedObjs = []
        self.selectedObjsInitPlc = []

        if viewObj:
            Gui.ActiveDocument.openCommand("Edit Exploded View")

            self.viewObj = viewObj
            for move in self.viewObj.Group:
                move.Visibility = True
            self.onMovesChanged()

        else:
            Gui.ActiveDocument.openCommand("Create Exploded View")
            self.createExplodedViewObject()

        Gui.Selection.addSelectionGate(
            ExplodedViewSelGate(self.assembly, self.viewObj), Gui.Selection.ResolveMode.NoResolve
        )
        Gui.Selection.addObserver(self, Gui.Selection.ResolveMode.NoResolve)

        self.viewObj.Proxy.setMovesChangedCallback(self.onMovesChanged)
        self.callbackMove = view.addEventCallback("SoLocation2Event", self.moveMouse)
        self.callbackClick = view.addEventCallback("SoMouseButtonEvent", self.clickMouse)
        self.callbackKey = view.addEventCallback("SoKeyboardEvent", self.KeyboardEvent)

        self.selectingFeature = False
        self.form.LabelAlignDragger.setVisible(False)
        self.presel_ref = None

        self.blockSetDragger = False
        self.blockDraggerMove = True
        self.currentStep = None
        self.radialExplosion = False

        self.scrubBar = None
        if App.GuiUp:
            self.scrubBar = show_exploded_scrub_bar(
                self.viewObj,
                initial_plcs=self.initialPlcs,
                managed_by_task=True,
            )

        self.viewObj.purgeTouched()

    def accept(self):
        self.deactivate()
        UtilsAssembly.restoreAssemblyPartsPlacements(self.assembly, self.initialPlcs)
        for move in self.viewObj.Group:
            move.Visibility = False
        commands = ""
        for move in self.viewObj.Group:
            more = UtilsAssembly.generatePropertySettings(move)
            commands = commands + more
        Gui.doCommand(commands[:-1])  # Don't use the last \n
        Gui.ActiveDocument.commitCommand()

        self.viewObj.purgeTouched()

        return True

    def reject(self):
        self.deactivate()
        Gui.ActiveDocument.abortCommand()
        App.activeDocument().recompute()
        return True

    def deactivate(self):
        if getattr(self, "scrubBar", None) is not None:
            close_exploded_scrub_bar(restore=False)
            self.scrubBar = None
        pref = Preferences.preferences()
        pref.SetBool("PartsAsSingleSolid", self.form.CheckBox_PartsAsSingleSolid.isChecked())

        view = Gui.activeDocument().activeView()
        view.removeDraggerCallback(self.asmDragger, "addFinishCallback", self.cbFin)
        view.removeDraggerCallback(self.asmDragger, "addMotionCallback", self.cbMov)

        self.assembly.ViewObject.DraggerVisibility = False
        self.assembly.ViewObject.EnableMovement = True

        Gui.Selection.removeSelectionGate()
        Gui.Selection.removeObserver(self)
        Gui.Selection.clearSelection()

        self.viewObj.Proxy.setMovesChangedCallback(None)
        view.removeEventCallback("SoLocation2Event", self.callbackMove)
        view.removeEventCallback("SoMouseButtonEvent", self.callbackClick)
        view.removeEventCallback("SoKeyboardEvent", self.callbackKey)

        if Gui.Control.activeDialog():
            Gui.Control.closeDialog()

    def setDragger(self):
        if self.blockSetDragger:
            return

        self.dismissCurrentStep()
        self.selectedRefs = []
        self.selectedObjs = []
        self.selectedObjsInitPlc = []
        selection = Gui.Selection.getSelectionEx("*", 0)
        if not selection:
            self.enableDragger(False)
            return
        for sel in selection:
            # If you select 2 solids (bodies for example) within an assembly.
            # There'll be a single sel but 2 SubElementNames.

            if not sel.SubElementNames:
                # no subnames, so its a root assembly itself that is selected.
                Gui.Selection.removeSelection(sel.Object)
                continue

            for sub_name in sel.SubElementNames:
                moving_part, new_sub = UtilsAssembly.getComponentReference(
                    self.assembly, sel.Object, sub_name
                )
                if not moving_part:
                    continue

                ref = [moving_part, [new_sub]]
                obj = UtilsAssembly.getObject(ref)
                element_name = UtilsAssembly.getElementName(sub_name)

                # Only objects within the assembly, not the assembly and not elements.
                if obj is None or moving_part is None or obj == self.assembly or element_name != "":
                    Gui.Selection.removeSelection(sel.Object, sub_name)
                    continue

                partAsSolid = self.form.CheckBox_PartsAsSingleSolid.isChecked()
                if partAsSolid:
                    obj = moving_part

                # truncate the sub name at obj.Name
                if partAsSolid:
                    # We handle both cases separately because with external files there
                    # can be several times the same name. For containing part we are sure it's
                    # the first instance, for the object we are sure it's the last.
                    ref[1][0] = UtilsAssembly.truncateSubAtLast(ref[1][0], obj.Name)
                else:
                    ref[1][0] = UtilsAssembly.truncateSubAtFirst(ref[1][0], obj.Name)

                if not obj in self.selectedObjs and hasattr(obj, "Placement"):
                    ref = [sel.Object, [sub_name]]
                    self.selectedRefs.append(ref)
                    self.selectedObjs.append(obj)
                    self.selectedObjsInitPlc.append(App.Placement(obj.Placement))

        if len(self.selectedObjs) != 0:
            self.enableDragger(True)
            self.onAlignToCenter()

        else:
            self.enableDragger(False)

    def enableDragger(self, val):
        self.assembly.ViewObject.DraggerVisibility = val
        self.form.btnAlignDragger.setEnabled(val)
        if val:
            self.form.btnAlignDragger.setText("Align dragger to...")
        else:
            self.form.btnAlignDragger.setText("Select a part")

    def onMovesChanged(self):
        # First reset positions
        UtilsAssembly.restoreAssemblyPartsPlacements(self.assembly, self.initialPlcs)

        self.viewObj.Proxy.applyMoves(self.viewObj, self.com, self.size)

        self.rebuildStepList()

    def rebuildStepList(self):
        self.form.stepList.clear()
        self.moveSpinboxes.clear()
        for move in self.viewObj.Group:
            item = QtWidgets.QListWidgetItem()
            item.setData(QtCore.Qt.UserRole, move.Name)
            self.form.stepList.addItem(item)

            row = QtWidgets.QWidget(self.form.stepList)
            layout = QtWidgets.QHBoxLayout(row)
            layout.setContentsMargins(4, 0, 4, 0)
            row.setContextMenuPolicy(QtCore.Qt.CustomContextMenu)
            row.customContextMenuRequested.connect(
                lambda position, currentItem=item, widget=row: self.showStepContextMenu(
                    currentItem, widget.mapToGlobal(position)
                )
            )

            label = QtWidgets.QLabel(move.Label, row)
            layout.addWidget(label)
            layout.addStretch()

            mode = movementEditMode(move)
            if mode in ("Distance", "Angle"):
                spinbox = Gui.UiLoader().createWidget("Gui::QuantitySpinBox")
                spinbox.setParent(row)
                spinbox.setContextMenuPolicy(QtCore.Qt.CustomContextMenu)
                spinbox.customContextMenuRequested.connect(
                    lambda position, currentItem=item, widget=spinbox: self.showStepContextMenu(
                        currentItem, widget.mapToGlobal(position)
                    )
                )
                if mode == "Angle":
                    spinbox.setProperty("unit", "deg")
                    spinbox.setProperty("minimum", -360.0)
                    spinbox.setProperty("maximum", 360.0)
                    spinbox.setProperty(
                        "rawValue",
                        math.degrees(move.MovementTransform.Rotation.Angle),
                    )
                    spinbox.setToolTip(
                        QtWidgets.QApplication.translate(
                            "Assembly", "Angle of this exploded-view move"
                        )
                    )
                else:
                    spinbox.setProperty("unit", "mm")
                    spinbox.setProperty("minimum", 0.0)
                    spinbox.setProperty("maximum", 1.0e9)
                    spinbox.setProperty("rawValue", move.MovementTransform.Base.Length)
                    spinbox.setToolTip(
                        QtWidgets.QApplication.translate(
                            "Assembly", "Distance of this exploded-view move"
                        )
                    )
                spinbox.valueChanged.connect(
                    lambda _value, currentMove=move: self.onMoveValueChanged(currentMove)
                )
                layout.addWidget(spinbox)
                self.moveSpinboxes[move.Name] = spinbox

            item.setSizeHint(row.sizeHint())
            self.form.stepList.setItemWidget(item, row)

            if mode == "Distance" and move.MovementTransform.Base.Length > 0:
                direction = App.Vector(move.MovementTransform.Base)
                direction.normalize()
                self.moveDirections[move.Name] = direction

    def onItemClicked(self, item):
        Gui.Selection.clearSelection()
        moveName = item.data(QtCore.Qt.UserRole)
        Gui.Selection.addSelection(self.viewObj.Document.Name, moveName, "")
        # we give back the focus to the item as addSelection gave the focus to the 3dview
        self.form.stepList.setCurrentItem(item)

    def onStepContextMenu(self, position):
        item = self.form.stepList.itemAt(position)
        if item is None:
            return
        self.showStepContextMenu(
            item,
            self.form.stepList.viewport().mapToGlobal(position),
        )

    def showStepContextMenu(self, item, globalPosition):
        self.form.stepList.setCurrentItem(item)
        move = self.viewObj.Document.getObject(item.data(QtCore.Qt.UserRole))
        if move is None:
            return

        menu = QMenu(self.form.stepList)
        editPlacement = menu.addAction(
            QtWidgets.QApplication.translate("Assembly", "Edit placement")
        )
        selectedAction = menu.exec_(globalPosition)
        if selectedAction == editPlacement:
            previousTransform = [App.Placement(move.MovementTransform)]

            def onPlacementChanged():
                self.onMovePlacementChanged(move, previousTransform[0])
                previousTransform[0] = App.Placement(move.MovementTransform)

            UtilsAssembly.openEditingPlacementDialog(
                move,
                "MovementTransform",
                onPlacementChanged,
            )

    def onMovePlacementChanged(self, move, oldTransform=None):
        if oldTransform is not None:
            self.adjustDependentMoves(move, oldTransform)
        self.onMovesChanged()
        self.updateDraggerFromMoveObjects(move)
        self.syncDraggerBaseline()

    def onMoveValueChanged(self, move):
        spinbox = self.moveSpinboxes.get(move.Name)
        if spinbox is None:
            return

        value = spinbox.property("rawValue")
        oldTransform = App.Placement(move.MovementTransform)
        if movementEditMode(move) == "Angle":
            if not setMovementAngle(move, value):
                self.updateMoveSpinbox(move)
                return
        else:
            direction = setMovementDistance(move, value, self.moveDirections.get(move.Name))
            if direction is None:
                self.updateMoveSpinbox(move)
                return
            self.moveDirections[move.Name] = direction

        self.adjustDependentMoves(move, oldTransform)
        UtilsAssembly.restoreAssemblyPartsPlacements(self.assembly, self.initialPlcs)
        self.viewObj.Proxy.applyMoves(self.viewObj, self.com, self.size)
        self.updateDraggerFromMoveObjects(move)
        self.syncDraggerBaseline()

    def adjustDependentMoves(self, changedMove, oldChangedTransform):
        moves = list(self.viewObj.Group)
        try:
            changedIndex = moves.index(changedMove)
        except ValueError:
            return

        oldPlacements = {
            name: App.Placement(placement) for name, placement in self.initialPlcs.items()
        }
        newPlacements = oldPlacements.copy()

        for i, move in enumerate(moves):
            objs, _refs = moveObjectsAndReferences(move)
            objNames = [obj.Name for obj in objs]
            transformBeforeAdjustment = App.Placement(move.MovementTransform)

            if i > changedIndex and move.MoveType == "Normal":
                for objName in objNames:
                    oldPlacement = oldPlacements.get(objName)
                    newPlacement = newPlacements.get(objName)
                    if oldPlacement is None or newPlacement is None:
                        continue

                    delta = newPlacement * oldPlacement.inverse()
                    if placementIsIdentity(delta):
                        continue

                    move.MovementTransform = delta * move.MovementTransform * delta.inverse()
                    break

            oldTransform = oldChangedTransform if move == changedMove else transformBeforeAdjustment
            newTransform = move.MovementTransform
            for objName in objNames:
                if objName in oldPlacements:
                    oldPlacements[objName] = oldTransform * oldPlacements[objName]
                if objName in newPlacements:
                    newPlacements[objName] = newTransform * newPlacements[objName]

    def updateDraggerFromMoveObjects(self, move):
        objs, refs = moveObjectsAndReferences(move)
        if not objs:
            return

        draggerPlacement = UtilsAssembly.getGlobalPlacement(refs[0], objs[0])
        draggerPlacement = App.Placement(draggerPlacement)
        draggerPlacement.Base = UtilsAssembly.getCenterOfBoundingBox(objs, refs)

        self.blockDraggerMove = True
        self.assembly.ViewObject.DraggerPlacement = draggerPlacement
        self.blockDraggerMove = False

    def syncDraggerBaseline(self):
        self.initialDraggerPlc = App.Placement(self.assembly.ViewObject.DraggerPlacement)
        for i, obj in enumerate(getattr(self, "selectedObjs", [])):
            self.selectedObjsInitPlc[i] = App.Placement(obj.Placement)

    def updateMoveSpinbox(self, move):
        spinbox = self.moveSpinboxes.get(move.Name)
        if spinbox is None:
            return

        if movementEditMode(move) == "Angle":
            value = math.degrees(move.MovementTransform.Rotation.Angle)
        else:
            base = move.MovementTransform.Base
            value = base.Length
            if base.Length > 0:
                direction = App.Vector(base)
                direction.normalize()
                self.moveDirections[move.Name] = direction

        spinbox.blockSignals(True)
        spinbox.setProperty("rawValue", value)
        spinbox.blockSignals(False)

    def onRadialClicked(self):
        self.dismissCurrentStep()

        # Add to selection all the movable parts
        partsAsSolid = self.form.CheckBox_PartsAsSingleSolid.isChecked()
        assemblyParts = UtilsAssembly.getMovablePartsWithin(self.assembly, partsAsSolid)
        self.blockSetDragger = True
        for part in assemblyParts:
            Gui.Selection.addSelection(part, "")
        self.blockSetDragger = False
        self.setDragger()

        self.radialExplosion = True

    def onAlignTo(self):
        self.alignMode = "Custom"
        self.selectingFeature = True
        # We use greedy selection to prevent that clicking again on the solid
        # clears selection before trying to select the whole assembly
        Gui.Selection.setSelectionStyle(Gui.Selection.SelectionStyle.GreedySelection)
        self.enableDragger(False)
        self.form.LabelAlignDragger.setVisible(True)

    def endSelectionMode(self):
        self.selectingFeature = False
        self.enableDragger(True)
        Gui.Selection.setSelectionStyle(Gui.Selection.SelectionStyle.NormalSelection)
        self.form.LabelAlignDragger.setVisible(False)

    def onAlignToCenter(self):
        self.alignMode = "Center"
        self.setDraggerObjectPlc()

    def onAlignToPartOrigin(self):
        self.alignMode = "PartOrigin"
        self.setDraggerObjectPlc()

    def findDraggerInitialPlc(self):
        if len(self.selectedObjs) == 0:
            return

        if self.alignMode == "Custom":
            self.initialDraggerPlc = App.Placement(self.assembly.ViewObject.DraggerPlacement)
        else:
            plc = UtilsAssembly.getGlobalPlacement(self.selectedRefs[0], self.selectedObjs[0])
            self.initialDraggerPlc = App.Placement(plc)
            if self.alignMode == "Center":
                self.initialDraggerPlc.Base = UtilsAssembly.getCenterOfBoundingBox(
                    self.selectedObjs, self.selectedRefs
                )

    def setDraggerObjectPlc(self):
        self.findDraggerInitialPlc()

        self.blockDraggerMove = True
        self.assembly.ViewObject.DraggerPlacement = self.initialDraggerPlc
        self.blockDraggerMove = False

    def createExplodedViewObject(self):

        Gui.addModule("UtilsAssembly")
        commands = (
            f'assembly = App.ActiveDocument.getObject("{self.assembly.Name}")\n'
            "view_group = UtilsAssembly.getViewGroup(assembly)\n"
            'viewObj = view_group.newObject("App::FeaturePython", "Exploded View")\n'
            "CommandCreateView.ExplodedView(viewObj)"
        )
        Gui.doCommand(commands)
        self.viewObj = Gui.doCommandEval("viewObj")
        Gui.doCommandGui("CommandCreateView.ViewProviderExplodedView(viewObj.ViewObject)")

    def createExplodedStepObject(self):
        moveType_index = 0
        if self.radialExplosion:
            self.radialExplosion = False
            moveType_index = 1  # 1 = type_index of "Radial"

        commands = (
            f'assembly = App.ActiveDocument.getObject("{self.assembly.Name}")\n'
            'currentStep = assembly.newObject("App::FeaturePython", "Move")\n'
            f"CommandCreateView.ExplodedViewStep(currentStep, {moveType_index})"
        )
        Gui.doCommand(commands)
        self.currentStep = Gui.doCommandEval("currentStep")
        Gui.doCommandGui("CommandCreateView.ViewProviderExplodedViewStep(currentStep.ViewObject)")

        self.currentStep.MovementTransform = App.Placement()

        # Note: the rootObj of all our refs must be the same since all the
        # objects are within assembly. So we put all the sub in a single ref.
        listOfSubs = []
        for ref in self.selectedRefs:
            listOfSubs.append(ref[1][0])
        self.currentStep.References = [self.selectedRefs[0][0], listOfSubs]

        # Note: self.viewObj.Group.append(self.currentStep) does not work
        listOfMoves = self.viewObj.Group
        listOfMoves.append(self.currentStep)
        self.viewObj.Group = listOfMoves

    def dismissCurrentStep(self):
        if self.currentStep is None:
            return

        for obj, init_plc in zip(self.selectedObjs, self.selectedObjsInitPlc):
            obj.Placement = init_plc

        Gui.doCommand(f'App.ActiveDocument.removeObject("{self.currentStep.Name}")')
        self.currentStep = None

        Gui.Selection.clearSelection()

    def draggerMoved(self, event):
        if self.blockDraggerMove:
            return

        if self.currentStep is None:
            self.createExplodedStepObject()

        # reset the objects position to their position before the current move.
        for obj, init_plc in zip(self.selectedObjs, self.selectedObjsInitPlc):
            obj.Placement = init_plc

        # we update the move Placement.
        draggerPlc = self.assembly.ViewObject.DraggerPlacement
        previousEditorMode = movementEditMode(self.currentStep)
        self.currentStep.MovementTransform = draggerPlc * self.initialDraggerPlc.inverse()
        translation = (draggerPlc.Base - self.initialDraggerPlc.Base).Length
        rotation = self.currentStep.MovementTransform.Rotation.Angle
        translationTolerance = draggerTranslationTolerance(
            self.initialDraggerPlc,
            draggerPlc,
        )
        if (
            self.currentStep.MoveType != "Radial"
            and rotation > Precision.angular()
            and translation <= translationTolerance
        ):
            self.currentStep.MovementTransform.Base = (
                self.initialDraggerPlc.Base
                - self.currentStep.MovementTransform.Rotation.multVec(self.initialDraggerPlc.Base)
            )
        elif translation > translationTolerance:
            self.currentStep.MovementTransform = App.Placement(
                draggerPlc.Base - self.initialDraggerPlc.Base,
                App.Rotation(),
            )

        self.currentStep.Label = movementLabel(self.currentStep)
        if movementEditMode(self.currentStep) != previousEditorMode:
            self.rebuildStepList()
        self.updateMoveSpinbox(self.currentStep)

        # Apply the move
        self.currentStep.Proxy.applyStep(self.currentStep, self.com, self.size)

    def draggerFinished(self, event):
        isRadial = self.currentStep.MoveType == "Radial"
        self.currentStep = None
        self.onMovesChanged()

        if isRadial:
            Gui.Selection.clearSelection()
            return

        # Reset the initial placements
        self.findDraggerInitialPlc()

        for i, obj in enumerate(self.selectedObjs):
            self.selectedObjsInitPlc[i] = App.Placement(obj.Placement)

    def moveMouse(self, info):
        if not self.selectingFeature:
            return

        view = Gui.activeDocument().activeView()
        cursor_info = view.getObjectInfo(view.getCursorPos())

        if not cursor_info or not self.presel_ref:
            self.assembly.ViewObject.DraggerVisibility = False
            return

        ref = self.presel_ref
        element_name = UtilsAssembly.getElementName(ref[1][0])

        if element_name == "":
            vertex_name = ""
        else:
            newPos = App.Vector(cursor_info["x"], cursor_info["y"], cursor_info["z"])
            vertex_name = UtilsAssembly.findElementClosestVertex(self.assembly, ref, newPos)

        ref = UtilsAssembly.addVertexToReference(ref, vertex_name)

        plc = UtilsAssembly.findPlacement(ref)
        global_plc = UtilsAssembly.getGlobalPlacement(ref)
        plc = global_plc * plc

        self.blockDraggerMove = True
        self.assembly.ViewObject.DraggerPlacement = plc
        self.blockDraggerMove = False
        self.assembly.ViewObject.DraggerVisibility = True

    def clickMouse(self, info):
        if info["Button"] == "BUTTON2" and info["State"] == "DOWN":
            if self.selectingFeature:
                self.endSelectionMode()

    # 3D view keyboard handler
    def KeyboardEvent(self, info):
        if info["State"] == "UP" and info["Key"] == "ESCAPE":
            if self.currentStep is None:
                self.reject()
            else:
                if self.selectingFeature:
                    self.endSelectionMode()
                else:
                    self.dismissCurrentStep()

    # Taskbox keyboard event handler
    def eventFilter(self, watched, event):
        if self.form is not None and watched == self.form.stepList:
            if event.type() == QtCore.QEvent.ShortcutOverride:
                if event.key() == QtCore.Qt.Key_Delete:
                    event.accept()
                    return True  # Indicate that the event has been handled
                return False

            elif event.type() == QtCore.QEvent.KeyPress:
                if event.key() == QtCore.Qt.Key_Delete:
                    selected_indexes = self.form.stepList.selectedIndexes()
                    sorted_indexes = sorted(selected_indexes, key=lambda x: x.row(), reverse=True)
                    for index in sorted_indexes:
                        row = index.row()
                        if row < len(self.viewObj.Group):
                            move = self.viewObj.Group[row]
                            # First remove the link from the viewObj
                            self.viewObj.Group.remove(move)
                            # Delete the object
                            move.Document.removeObject(move.Name)

                    return True  # Consume the event

        return super().eventFilter(watched, event)

    # selectionObserver stuff
    def addSelection(self, doc_name, obj_name, sub_name, mousePos):
        if self.selectingFeature:
            Gui.Selection.removeSelection(doc_name, obj_name, sub_name)
            return

        else:
            rootObj = App.getDocument(doc_name).getObject(obj_name)
            moving_part, new_sub = UtilsAssembly.getComponentReference(
                self.assembly, rootObj, sub_name
            )
            ref = [moving_part, [new_sub]]
            obj = UtilsAssembly.getObject(ref)

            if obj is None or moving_part is None:
                return

            if self.form.CheckBox_PartsAsSingleSolid.isChecked():
                part = moving_part
            else:
                part = obj

            element_name = UtilsAssembly.getElementName(sub_name)

            if element_name != "":
                # When selecting, we do not want to select an element, but only the containing part.
                Gui.Selection.removeSelection(doc_name, obj_name, sub_name)
                if Gui.Selection.isSelected(part, ""):
                    Gui.Selection.removeSelection(part, "")
                else:
                    Gui.Selection.addSelection(part, "")
            else:
                self.setDragger()
                pass

    def removeSelection(self, doc_name, obj_name, sub_name, mousePos=None):
        if self.selectingFeature:
            self.endSelectionMode()
            self.findDraggerInitialPlc()
            return

        element_name = UtilsAssembly.getElementName(sub_name)
        if element_name == "":
            self.setDragger()
            pass

    def setPreselection(self, doc_name, obj_name, sub_name):
        if not self.selectingFeature or not sub_name:
            self.presel_ref = None
            return

        self.presel_ref = [App.getDocument(doc_name).getObject(obj_name), [sub_name]]

    def clearSelection(self, doc_name):
        self.form.stepList.clearSelection()
        self.setDragger()


def interpolate_placement(start_plc, end_plc, fraction):
    """Smoothly interpolate between two App.Placements (linear position + SLERP rotation)."""
    t = max(0.0, min(1.0, float(fraction)))
    base = start_plc.Base + (end_plc.Base - start_plc.Base) * t
    try:
        rot = start_plc.Rotation.slerp(end_plc.Rotation, t)
    except Exception:
        rot = end_plc.Rotation if t >= 0.5 else start_plc.Rotation
    return App.Placement(base, rot)


def apply_exploded_fraction(view_obj, initial_plcs, final_plcs, fraction):
    """Apply an exploded-view interpolation factor ``fraction`` in [0.0, 1.0].

    Callable headlessly for testing and by ExplodedViewScrubBar.
    """
    t = max(0.0, min(1.0, float(fraction)))
    for part, end_plc in final_plcs.items():
        if part is None or not hasattr(part, "Placement"):
            continue
        start_plc = initial_plcs.get(part.Name, part.Placement)
        part.Placement = interpolate_placement(start_plc, end_plc, t)
    for move in getattr(view_obj, "Group", []):
        if hasattr(move, "Visibility"):
            move.Visibility = t > 0.01


def _find_exploded_views_in_assembly(assembly):
    if assembly is None:
        return []
    views = []
    for obj in getattr(assembly, "Group", []):
        if hasattr(obj, "Proxy") and isinstance(obj.Proxy, ExplodedView):
            views.append(obj)
        elif hasattr(obj, "Group"):
            for child in obj.Group:
                if hasattr(child, "Proxy") and isinstance(child.Proxy, ExplodedView):
                    views.append(child)
    return views


_active_scrub_bar = None


if App.GuiUp:

    class ExplodedViewScrubBar(QtWidgets.QFrame):
        """Light translucent floating scrub bar (0%–100%, Play/Collapse, Send to Drawing)."""

        def __init__(self, view_obj, initial_plcs=None, managed_by_task=False, parent=None):
            if parent is None:
                mw = Gui.getMainWindow()
                mdi = mw.findChild(QtWidgets.QMdiArea) if mw else None
                parent = mdi if mdi is not None else mw
            super().__init__(parent)
            self.setObjectName("ExplodedViewScrubBar")
            self.setAttribute(QtCore.Qt.WA_StyledBackground, True)
            self.setStyleSheet(
                "QFrame#ExplodedViewScrubBar {"
                "  background: rgba(248, 250, 252, 236);"
                "  border: 1px solid rgba(15, 23, 42, 42);"
                "  border-radius: 9px;"
                "}"
                "QLabel { color: #1E293B; font-size: 11px; font-weight: 600; }"
                "QPushButton, QToolButton {"
                "  background: rgba(255, 255, 255, 210);"
                "  color: #1E293B;"
                "  border: 1px solid rgba(15, 23, 42, 34);"
                "  border-radius: 5px;"
                "  padding: 3px 8px;"
                "  font-size: 11px;"
                "  font-weight: 600;"
                "}"
                "QPushButton:hover, QToolButton:hover {"
                "  background: rgba(37, 99, 235, 22);"
                "  border-color: rgba(37, 99, 235, 110);"
                "}"
                "QPushButton#explodeSendToDrawingBtn {"
                "  background: #2563EB;"
                "  color: #FFFFFF;"
                "  border: none;"
                "}"
                "QPushButton#explodeSendToDrawingBtn:hover { background: #1D4ED8; }"
            )

            self.view_obj = view_obj
            self.assembly = view_obj.Proxy.getAssembly(view_obj) if view_obj and view_obj.Proxy else None
            self.managed_by_task = managed_by_task
            self.initial_plcs = (
                dict(initial_plcs)
                if initial_plcs is not None
                else (
                    UtilsAssembly.saveAssemblyPartsPlacements(self.assembly)
                    if self.assembly is not None
                    else {}
                )
            )
            self.final_plcs = {}
            self._playing = False
            self._direction = 1

            lay = QtWidgets.QHBoxLayout(self)
            lay.setContentsMargins(10, 5, 8, 5)
            lay.setSpacing(6)

            title = QtWidgets.QLabel("Explode")
            lay.addWidget(title)

            self.slider = QtWidgets.QSlider(QtCore.Qt.Horizontal, self)
            self.slider.setObjectName("explodeScrubSlider")
            self.slider.setRange(0, 100)
            self.slider.setValue(100 if managed_by_task else 0)
            self.slider.setFixedWidth(160)
            self.slider.valueChanged.connect(self._on_slider_changed)
            lay.addWidget(self.slider)

            self.pct_label = QtWidgets.QLabel(f"{self.slider.value()}%", self)
            self.pct_label.setObjectName("explodeScrubPctLabel")
            self.pct_label.setFixedWidth(36)
            lay.addWidget(self.pct_label)

            self.play_btn = QtWidgets.QToolButton(self)
            self.play_btn.setObjectName("explodePlayBtn")
            self.play_btn.setText("▶ Play")
            self.play_btn.clicked.connect(self._on_toggle_play)
            lay.addWidget(self.play_btn)

            self.collapse_btn = QtWidgets.QToolButton(self)
            self.collapse_btn.setObjectName("explodeCollapseBtn")
            self.collapse_btn.setText("Collapse")
            self.collapse_btn.clicked.connect(self.collapse)
            lay.addWidget(self.collapse_btn)

            self.drawing_btn = QtWidgets.QPushButton("Send to Drawing", self)
            self.drawing_btn.setObjectName("explodeSendToDrawingBtn")
            self.drawing_btn.clicked.connect(self.send_to_drawing)
            lay.addWidget(self.drawing_btn)

            if not managed_by_task:
                self.close_btn = QtWidgets.QToolButton(self)
                self.close_btn.setObjectName("explodeCloseBtn")
                self.close_btn.setText("✕")
                self.close_btn.clicked.connect(lambda: close_exploded_scrub_bar(restore=True))
                lay.addWidget(self.close_btn)

            self._timer = QtCore.QTimer(self)
            self._timer.setInterval(33)
            self._timer.timeout.connect(self._on_anim_tick)

            self.refresh_targets()
            self.adjustSize()
            self._reposition()
            self.show()
            self.raise_()

        def refresh_targets(self):
            if self.view_obj is None or self.assembly is None or not hasattr(self.view_obj, "Proxy"):
                return
            # Compute final placements cleanly from un-exploded initial snapshot
            cur_plcs = UtilsAssembly.saveAssemblyPartsPlacements(self.assembly)
            UtilsAssembly.restoreAssemblyPartsPlacements(self.assembly, self.initial_plcs)
            try:
                self.final_plcs, _ = self.view_obj.Proxy._calculateExplodedPlacements(self.view_obj)
            finally:
                UtilsAssembly.restoreAssemblyPartsPlacements(self.assembly, cur_plcs)

        def _reposition(self):
            parent = self.parentWidget()
            if parent is None:
                return
            self.adjustSize()
            x = max(12, (parent.width() - self.width()) // 2)
            y = max(12, parent.height() - self.height() - 46)
            self.move(x, y)
            self.raise_()

        def set_percent(self, pct):
            self.slider.setValue(max(0, min(100, int(pct))))

        def _on_slider_changed(self, value):
            self.pct_label.setText(f"{value}%")
            if not self.final_plcs:
                self.refresh_targets()
            apply_exploded_fraction(self.view_obj, self.initial_plcs, self.final_plcs, value / 100.0)

        def _on_toggle_play(self):
            if self._playing:
                self._stop_play()
                return
            self.refresh_targets()
            self._playing = True
            self._direction = -1 if self.slider.value() >= 100 else 1
            self.play_btn.setText("❚❚ Pause")
            self._timer.start()

        def _stop_play(self):
            self._playing = False
            self._timer.stop()
            self.play_btn.setText("▶ Play")

        def _on_anim_tick(self):
            nxt = self.slider.value() + self._direction * 4
            if nxt >= 100:
                self.slider.setValue(100)
                self._stop_play()
            elif nxt <= 0:
                self.slider.setValue(0)
                self._stop_play()
            else:
                self.slider.setValue(nxt)

        def collapse(self):
            self._stop_play()
            self.slider.setValue(0)

        def send_to_drawing(self):
            if self.view_obj is None or self.assembly is None:
                return
            doc = self.assembly.Document
            if doc is None:
                return
            try:
                Gui.activateWorkbench("DrawingWorkbench")
            except Exception:
                pass
            page = None
            for obj in doc.Objects:
                if obj.isDerivedFrom("TechDraw::DrawPage"):
                    page = obj
                    break
            if page is None:
                page = doc.addObject("TechDraw::DrawPage", "ExplodedSheet")
                tmpl = doc.addObject("TechDraw::DrawSVGTemplate", "ExplodedTemplate")
                tmpl_path = os.path.join(
                    App.getResourceDir(),
                    "Mod",
                    "TechDraw",
                    "Templates",
                    "A3_Landscape_blank.svg",
                )
                if os.path.exists(tmpl_path):
                    tmpl.Template = tmpl_path
                page.Template = tmpl
            dv = doc.addObject("TechDraw::DrawViewPart", "ExplodedDrawingView")
            dv.Label = "Exploded View"
            dv.Source = [self.view_obj]
            dv.Direction = App.Vector(1, -1, 1)
            page.addView(dv)
            doc.recompute()
            if page.ViewObject:
                page.ViewObject.show()

        def restore_and_close(self, restore=True):
            self._stop_play()
            if restore and self.assembly is not None:
                UtilsAssembly.restoreAssemblyPartsPlacements(self.assembly, self.initial_plcs)
                for move in getattr(self.view_obj, "Group", []):
                    move.Visibility = False
            self.hide()
            self.deleteLater()

    def show_exploded_scrub_bar(view_obj, initial_plcs=None, managed_by_task=False):
        global _active_scrub_bar
        close_exploded_scrub_bar(restore=not managed_by_task)
        _active_scrub_bar = ExplodedViewScrubBar(
            view_obj,
            initial_plcs=initial_plcs,
            managed_by_task=managed_by_task,
        )
        return _active_scrub_bar

    def close_exploded_scrub_bar(restore=True):
        global _active_scrub_bar
        if _active_scrub_bar is not None:
            try:
                _active_scrub_bar.restore_and_close(restore=restore)
            except RuntimeError:
                pass
            _active_scrub_bar = None

    class CommandExplodeScrub:
        def GetResources(self):
            return {
                "Pixmap": "Assembly_ExplodedView",
                "MenuText": QT_TRANSLATE_NOOP("Assembly_ExplodeScrub", "Scrub Exploded View"),
                "ToolTip": QT_TRANSLATE_NOOP(
                    "Assembly_ExplodeScrub",
                    "Toggle the interactive 0%–100% Exploded View slider, animation, and Send to Drawing bar.",
                ),
            }

        def IsActive(self):
            asm = UtilsAssembly.activeAssembly()
            return asm is not None and len(_find_exploded_views_in_assembly(asm)) > 0

        def Activated(self):
            global _active_scrub_bar
            if _active_scrub_bar is not None:
                close_exploded_scrub_bar(restore=True)
                return
            asm = UtilsAssembly.activeAssembly()
            views = _find_exploded_views_in_assembly(asm)
            if views:
                bar = show_exploded_scrub_bar(views[-1], managed_by_task=False)
                bar.set_percent(100)

    Gui.addCommand("Assembly_CreateView", CommandCreateView())
    Gui.addCommand("Assembly_ExplodeScrub", CommandExplodeScrub())
