// SPDX-License-Identifier: LGPL-2.1-or-later
// SPDX-FileCopyrightText: 2011 Werner Mayer
// SPDX-FileNotice: Part of the FreeCAD project.

/******************************************************************************
 *                                                                            *
 *   FreeCAD is free software: you can redistribute it and/or modify          *
 *   it under the terms of the GNU Lesser General Public License as           *
 *   published by the Free Software Foundation, either version 2.1            *
 *   of the License, or (at your option) any later version.                   *
 *                                                                            *
 *   FreeCAD is distributed in the hope that it will be useful,               *
 *   but WITHOUT ANY WARRANTY; without even the implied warranty              *
 *   of MERCHANTABILITY or FITNESS FOR A PARTICULAR PURPOSE.                  *
 *   See the GNU Lesser General Public License for more details.              *
 *                                                                            *
 *   You should have received a copy of the GNU Lesser General Public         *
 *   License along with FreeCAD. If not, see https://www.gnu.org/licenses     *
 *                                                                            *
 ******************************************************************************/


/// Qt Include Files
#include <Inventor/sensors/SoSensor.h>
#include <QApplication>
#include <QCheckBox>
#include <QDialog>
#include <QDialogButtonBox>
#include <QFrame>
#include <QGuiApplication>
#include <QHBoxLayout>
#include <QKeyEvent>
#include <QLabel>
#include <QLineEdit>
#include <QMouseEvent>
#include <QPainter>
#include <QPainterPath>
#include <QPixmap>
#include <QPointer>
#include <QRadioButton>
#include <QScreen>
#include <QSignalBlocker>
#include <QTimer>
#include <QToolButton>
#include <QVBoxLayout>

#include <Base/Tools.h>
#include <Gui/Application.h>
#include <Gui/BitmapFactory.h>
#include <Gui/CommandT.h>
#include <Gui/Document.h>
#include <Gui/MainWindow.h>
#include <Gui/Notifications.h>
#include <Gui/View3DInventor.h>
#include <Gui/View3DInventorViewer.h>
#include <Mod/Sketcher/App/GeometryFacade.h>
#include <Mod/Sketcher/App/SketchObject.h>
#include <App/Datums.h>

#include "EditDatumDialog.h"
#include "CommandSketcherTools.h"
#include "Utils.h"
#include "ViewProviderSketch.h"
#include "SketcherSettings.h"
#include "ui_InsertDatum.h"

#include <Precision.hxx>
#include <algorithm>
#include <cmath>
#include <numeric>


using namespace SketcherGui;

namespace
{

bool shouldUsePerPixelAlpha()
{
#if defined(Q_OS_MACOS) || defined(Q_OS_WIN)
    return true;
#else
    return QGuiApplication::platformName().contains(QStringLiteral("wayland"), Qt::CaseInsensitive);
#endif
}

QIcon makeVectorGlyphIcon(const std::function<void(QPainter&)>& drawFn)
{
    constexpr int kLogicalSize = 16;
    constexpr int kScale = 2;
    QPixmap pm(kLogicalSize * kScale, kLogicalSize * kScale);
    pm.setDevicePixelRatio(kScale);
    pm.fill(Qt::transparent);

    QPainter p(&pm);
    p.setRenderHint(QPainter::Antialiasing, true);
    drawFn(p);
    return QIcon(pm);
}

QIcon makeCheckIcon()
{
    return makeVectorGlyphIcon([](QPainter& p) {
        QPen pen(QColor(0x16, 0xa3, 0x4a), 2.1, Qt::SolidLine, Qt::RoundCap, Qt::RoundJoin);
        p.setPen(pen);
        QPainterPath path;
        path.moveTo(3.2, 8.6);
        path.lineTo(6.5, 11.8);
        path.lineTo(13.0, 4.5);
        p.drawPath(path);
    });
}

QIcon makeRejectIcon()
{
    return makeVectorGlyphIcon([](QPainter& p) {
        QPen pen(QColor(0xdc, 0x26, 0x26), 1.9, Qt::SolidLine, Qt::RoundCap, Qt::RoundJoin);
        p.setPen(pen);
        p.drawLine(QPointF(4.2, 4.2), QPointF(11.8, 11.8));
        p.drawLine(QPointF(11.8, 4.2), QPointF(4.2, 11.8));
    });
}

QIcon makeNameTagIcon()
{
    return makeVectorGlyphIcon([](QPainter& p) {
        QPen pen(QColor(0x47, 0x55, 0x69), 1.45, Qt::SolidLine, Qt::RoundCap, Qt::RoundJoin);
        p.setPen(pen);
        p.setBrush(Qt::NoBrush);
        QPainterPath tag;
        tag.moveTo(2.5, 7.5);
        tag.lineTo(7.5, 2.5);
        tag.lineTo(13.2, 2.5);
        tag.lineTo(13.2, 8.2);
        tag.lineTo(8.2, 13.2);
        tag.closeSubpath();
        p.drawPath(tag);
        p.setBrush(QColor(0x47, 0x55, 0x69));
        p.setPen(Qt::NoPen);
        p.drawEllipse(QPointF(10.5, 5.2), 1.15, 1.15);
    });
}

QIcon constraintTypeIcon(Sketcher::ConstraintType type)
{
    const char* iconName = "Constraint_Length";
    switch (type) {
        case Sketcher::Radius:
            iconName = "Constraint_Radius";
            break;
        case Sketcher::Diameter:
            iconName = "Constraint_Diameter";
            break;
        case Sketcher::Angle:
            iconName = "Constraint_InternalAngle";
            break;
        case Sketcher::SnellsLaw:
            iconName = "Constraint_SnellsLaw";
            break;
        default:
            iconName = "Constraint_Length";
            break;
    }
    QIcon ic = Gui::BitmapFactory().iconFromTheme(iconName);
    if (!ic.isNull()) {
        return ic;
    }
    return Gui::BitmapFactory().iconFromTheme("Constraint_Length");
}

class FloatingDatumDialog: public QDialog
{
public:
    explicit FloatingDatumDialog(QWidget* parent = nullptr)
        : QDialog(parent, Qt::Dialog | Qt::FramelessWindowHint)
        , m_usePerPixelAlpha(shouldUsePerPixelAlpha())
    {
        setObjectName(QStringLiteral("FloatingDatumDialog"));
        setWindowModality(Qt::ApplicationModal);
        if (m_usePerPixelAlpha) {
            setAttribute(Qt::WA_TranslucentBackground, true);
        }
        else {
            setWindowOpacity(0.86);
        }

        // Light, airy, high-contrast styling scoped strictly to the floating dimension pill
        setStyleSheet(QStringLiteral(
            "QDialog#FloatingDatumDialog { background: transparent; color: #0f172a; }"
            "QDialog#FloatingDatumDialog QAbstractSpinBox, "
            "QDialog#FloatingDatumDialog QLineEdit {"
            "  background-color: rgba(255, 255, 255, 240);"
            "  color: #0f172a;"
            "  border: 1px solid rgba(148, 163, 184, 195);"
            "  border-radius: 5px;"
            "  padding: 2px 6px;"
            "  font-size: 12px;"
            "  font-weight: 600;"
            "  selection-background-color: #3b82f6;"
            "  selection-color: #ffffff;"
            "}"
            "QDialog#FloatingDatumDialog QAbstractSpinBox:focus, "
            "QDialog#FloatingDatumDialog QLineEdit:focus {"
            "  border: 1.5px solid #3b82f6;"
            "  background-color: #ffffff;"
            "}"
            "QDialog#FloatingDatumDialog QAbstractSpinBox::up-button, "
            "QDialog#FloatingDatumDialog QAbstractSpinBox::down-button {"
            "  background-color: rgba(241, 245, 249, 235);"
            "  border-left: 1px solid rgba(203, 213, 225, 200);"
            "  width: 15px;"
            "}"
            "QDialog#FloatingDatumDialog QAbstractSpinBox::up-button:hover, "
            "QDialog#FloatingDatumDialog QAbstractSpinBox::down-button:hover {"
            "  background-color: rgba(219, 234, 254, 240);"
            "}"
            "QDialog#FloatingDatumDialog QToolButton {"
            "  background-color: transparent;"
            "  border: 1px solid transparent;"
            "  border-radius: 5px;"
            "  padding: 3px;"
            "}"
            "QDialog#FloatingDatumDialog QToolButton:hover {"
            "  background-color: rgba(15, 23, 42, 18);"
            "  border: 1px solid rgba(148, 163, 184, 140);"
            "}"
            "QDialog#FloatingDatumDialog QToolButton#datumAcceptBtn:hover {"
            "  background-color: rgba(22, 163, 74, 34);"
            "  border: 1px solid rgba(22, 163, 74, 140);"
            "}"
            "QDialog#FloatingDatumDialog QToolButton#datumRejectBtn:hover {"
            "  background-color: rgba(220, 38, 38, 30);"
            "  border: 1px solid rgba(220, 38, 38, 140);"
            "}"
            "QDialog#FloatingDatumDialog QToolButton:checked {"
            "  background-color: rgba(59, 130, 246, 38);"
            "  border: 1px solid rgba(59, 130, 246, 175);"
            "}"
            "QDialog#FloatingDatumDialog QFrame#datumDivider {"
            "  background-color: rgba(148, 163, 184, 140);"
            "}"
        ));
    }

    void bindInputWidgets(Gui::PrefQuantitySpinBox* valueEdit, QLineEdit* nameEdit)
    {
        m_valueEdit = valueEdit;
        m_nameEdit = nameEdit;
        if (m_valueEdit) {
            m_valueEdit->installEventFilter(this);
            if (QLineEdit* inner = m_valueEdit->findChild<QLineEdit*>()) {
                inner->installEventFilter(this);
            }
        }
        if (m_nameEdit) {
            m_nameEdit->installEventFilter(this);
        }
    }

    bool lastFocusedWasName() const
    {
        return m_lastFocusedWasName;
    }

    bool commitValueAndAccept()
    {
        if (m_committing) {
            return false;
        }
        Base::StateLocker guard(m_committing);
        if (m_valueEdit) {
            // QAbstractSpinBox::interpretText() is a no-op for QuantitySpinBox; send Return so
            // QuantitySpinBox::keyPressEvent runs validateInput() and normalization.
            QKeyEvent enterEvent(QEvent::KeyPress, Qt::Key_Return, Qt::NoModifier);
            QApplication::sendEvent(m_valueEdit, &enterEvent);
            if (!m_valueEdit->hasValidInput()) {
                m_valueEdit->setFocus();
                return false;
            }
        }
        accept();
        return true;
    }

protected:
    void showEvent(QShowEvent* event) override
    {
        QDialog::showEvent(event);
        if (!m_initialFocusApplied && m_valueEdit) {
            m_initialFocusApplied = true;
            const QString initialText = m_valueEdit->text();
            m_valueEdit->setFocus();
            if (!m_valueEdit->isReadOnly()) {
                m_valueEdit->selectNumber();
            }
            QPointer<Gui::PrefQuantitySpinBox> editPtr(m_valueEdit);
            QPointer<FloatingDatumDialog> selfPtr(this);
            QTimer::singleShot(0, m_valueEdit, [editPtr, selfPtr, initialText]() {
                if (!editPtr || !selfPtr || !editPtr->isVisible() || editPtr->isReadOnly()) {
                    return;
                }
                if (selfPtr->m_lastFocusedWasName || editPtr->text() != initialText) {
                    return;
                }
                editPtr->setFocus();
                editPtr->selectNumber();
            });
        }
    }

    void paintEvent(QPaintEvent* /*event*/) override
    {
        QPainter painter(this);
        painter.setRenderHint(QPainter::Antialiasing, true);

        const QRectF bounds = QRectF(rect()).adjusted(0.75, 0.75, -0.75, -0.75);
        const qreal radius = m_usePerPixelAlpha ? 8.0 : 4.0;

        // Luminous frosted light glass fill
        painter.setBrush(QColor(246, 250, 255, m_usePerPixelAlpha ? 214 : 238));
        painter.setPen(QPen(QColor(148, 163, 184, 210), 1.0));
        painter.drawRoundedRect(bounds, radius, radius);

        // Subtle inner top highlight for light glass depth
        painter.setBrush(Qt::NoBrush);
        painter.setPen(QPen(QColor(255, 255, 255, 190), 1.0));
        painter.drawRoundedRect(bounds.adjusted(1.0, 1.0, -1.0, -1.0), std::max(1.0, radius - 1.0), std::max(1.0, radius - 1.0));
    }

    void mousePressEvent(QMouseEvent* event) override
    {
        if (event && event->button() == Qt::LeftButton) {
            m_dragging = true;
            m_dragOffset = event->globalPosition().toPoint() - frameGeometry().topLeft();
            event->accept();
            return;
        }
        QDialog::mousePressEvent(event);
    }

    void mouseMoveEvent(QMouseEvent* event) override
    {
        if (m_dragging && event && (event->buttons() & Qt::LeftButton)) {
            move(event->globalPosition().toPoint() - m_dragOffset);
            event->accept();
            return;
        }
        QDialog::mouseMoveEvent(event);
    }

    void mouseReleaseEvent(QMouseEvent* event) override
    {
        if (m_dragging && event && event->button() == Qt::LeftButton) {
            m_dragging = false;
            event->accept();
            return;
        }
        QDialog::mouseReleaseEvent(event);
    }

    void keyPressEvent(QKeyEvent* event) override
    {
        if (!event) {
            return;
        }
        if (event->key() == Qt::Key_Escape) {
            reject();
            event->accept();
            return;
        }
        if (event->key() == Qt::Key_Return || event->key() == Qt::Key_Enter) {
            if (m_committing) {
                event->accept();
                return;
            }
            commitValueAndAccept();
            event->accept();
            return;
        }
        QDialog::keyPressEvent(event);
    }

    bool eventFilter(QObject* watched, QEvent* event) override
    {
        if (event && event->type() == QEvent::FocusIn) {
            if (watched == m_nameEdit) {
                m_lastFocusedWasName = true;
            }
            else if (watched == m_valueEdit
                     || (m_valueEdit && watched == m_valueEdit->findChild<QLineEdit*>())) {
                m_lastFocusedWasName = false;
            }
        }
        else if (event && event->type() == QEvent::KeyPress) {
            auto* ke = static_cast<QKeyEvent*>(event);
            if (ke->key() == Qt::Key_Escape) {
                reject();
                return true;
            }
            if (ke->key() == Qt::Key_Return || ke->key() == Qt::Key_Enter) {
                if (m_committing) {
                    return false;
                }
                commitValueAndAccept();
                return true;
            }
        }
        return QDialog::eventFilter(watched, event);
    }

private:
    bool m_usePerPixelAlpha {false};
    bool m_dragging {false};
    bool m_committing {false};
    bool m_initialFocusApplied {false};
    bool m_lastFocusedWasName {false};
    QPoint m_dragOffset;
    Gui::PrefQuantitySpinBox* m_valueEdit {nullptr};
    QLineEdit* m_nameEdit {nullptr};
};

}  // namespace

/* TRANSLATOR SketcherGui::EditDatumDialog */

bool SketcherGui::checkConstraintName(const Sketcher::SketchObject* sketch, std::string constraintName)
{
    if (!constraintName.empty() && constraintName != Base::Tools::getIdentifier(constraintName)) {
        Gui::NotifyUserError(
            sketch,
            QT_TRANSLATE_NOOP("Notifications", "Value Error"),
            QT_TRANSLATE_NOOP(
                "Notifications",
                "Invalid constraint name (must only contain alphanumericals and "
                "underscores, and must not start with digit)"
            )
        );
        return false;
    }

    return true;
}


EditDatumDialog::EditDatumDialog(int tid, ViewProviderSketch* vp, int ConstrNbr)
    : ConstrNbr(ConstrNbr)
    , success(false)
    , transactionID(tid)
{
    sketch = vp->getSketchObject();
    const std::vector<Sketcher::Constraint*>& Constraints = sketch->Constraints.getValues();
    Constr = Constraints[ConstrNbr];
}

EditDatumDialog::EditDatumDialog(int tid, Sketcher::SketchObject* pcSketch, int ConstrNbr)
    : sketch(pcSketch)
    , ConstrNbr(ConstrNbr)
    , transactionID(tid)
{
    const std::vector<Sketcher::Constraint*>& Constraints = sketch->Constraints.getValues();
    Constr = Constraints[ConstrNbr];
}

EditDatumDialog::~EditDatumDialog()
{}

std::unique_ptr<QDialog> EditDatumDialog::createFloatingDialog(QWidget* parent)
{
    return std::make_unique<FloatingDatumDialog>(parent);
}

void EditDatumDialog::configureFloatingUi(
    QDialog& dlg,
    Ui_InsertDatum& ui,
    Sketcher::ConstraintType constrType,
    bool allowExtraControls,
    bool initiallyShowName
)
{
    // Prevent InsertDatum.ui's showFormulaDialog->buttonBox::setHidden signal from re-showing OK/Cancel
    QObject::disconnect(ui.labelEdit, nullptr, ui.buttonBox, nullptr);
    ui.buttonBox->clear();

    // Hide legacy heavy form labels, checkboxes, radio buttons, and OK/Cancel text buttons
    ui.label->hide();
    ui.label_2->hide();
    ui.rbRadius->hide();
    ui.rbDiameter->hide();
    ui.cbDriving->hide();
    ui.buttonBox->hide();

    // Reparent interactive inputs into our sleek compact floating pill layout
    auto* pillHost = new QWidget(&dlg);
    pillHost->setObjectName(QStringLiteral("datumPillHost"));
    auto* pillLayout = new QVBoxLayout(pillHost);
    pillLayout->setContentsMargins(7, 5, 7, 5);
    pillLayout->setSpacing(5);

    auto* topRow = new QHBoxLayout();
    topRow->setContentsMargins(0, 0, 0, 0);
    topRow->setSpacing(4);

    // Leading constraint-type icon (doubles as drag handle)
    auto* typeIconLabel = new QLabel(pillHost);
    typeIconLabel->setObjectName(QStringLiteral("datumTypeIcon"));
    typeIconLabel->setPixmap(constraintTypeIcon(constrType).pixmap(16, 16));
    typeIconLabel->setFixedSize(20, 24);
    typeIconLabel->setAlignment(Qt::AlignCenter);
    typeIconLabel->setToolTip(ui.label->text());
    typeIconLabel->setCursor(Qt::SizeAllCursor);
    topRow->addWidget(typeIconLabel);

    ui.labelEdit->setParent(pillHost);
    ui.labelEdit->setMinimumWidth(116);
    ui.labelEdit->setMaximumHeight(26);
    topRow->addWidget(ui.labelEdit, 1);

    // Icon-only Accept (green checkmark) & Cancel (red cross) — no Cancel/OK text buttons
    auto* acceptBtn = new QToolButton(pillHost);
    acceptBtn->setObjectName(QStringLiteral("datumAcceptBtn"));
    acceptBtn->setIcon(makeCheckIcon());
    acceptBtn->setIconSize(QSize(15, 15));
    acceptBtn->setFixedSize(26, 26);
    acceptBtn->setAutoRaise(true);
    acceptBtn->setToolTip(tr("Accept (Enter)"));
    QObject::connect(acceptBtn, &QToolButton::clicked, &dlg, [&dlg, &ui]() {
        if (auto* floating = dynamic_cast<FloatingDatumDialog*>(&dlg)) {
            floating->commitValueAndAccept();
            return;
        }
        QKeyEvent enterEvent(QEvent::KeyPress, Qt::Key_Return, Qt::NoModifier);
        QApplication::sendEvent(ui.labelEdit, &enterEvent);
        if (ui.labelEdit->hasValidInput()) {
            dlg.accept();
        }
    });
    topRow->addWidget(acceptBtn);

    auto* rejectBtn = new QToolButton(pillHost);
    rejectBtn->setObjectName(QStringLiteral("datumRejectBtn"));
    rejectBtn->setIcon(makeRejectIcon());
    rejectBtn->setIconSize(QSize(14, 14));
    rejectBtn->setFixedSize(26, 26);
    rejectBtn->setAutoRaise(true);
    rejectBtn->setToolTip(tr("Cancel (Esc)"));
    QObject::connect(rejectBtn, &QToolButton::clicked, &dlg, &QDialog::reject);
    topRow->addWidget(rejectBtn);

    // Optional collapsible Name row (only expanded on tag click or if constraint already has a name)
    ui.name->setParent(pillHost);
    ui.name->setPlaceholderText(tr("Constraint name (optional)"));
    ui.name->setMaximumHeight(24);
    ui.name->setVisible(allowExtraControls && initiallyShowName);

    if (allowExtraControls) {
        auto* divider = new QFrame(pillHost);
        divider->setObjectName(QStringLiteral("datumDivider"));
        divider->setFrameShape(QFrame::VLine);
        divider->setFixedSize(1, 18);
        topRow->addWidget(divider);

        const bool isRadial = (constrType == Sketcher::Radius || constrType == Sketcher::Diameter);
        if (isRadial) {
            auto* radDiamBtn = new QToolButton(pillHost);
            radDiamBtn->setObjectName(QStringLiteral("datumRadiusDiamBtn"));
            radDiamBtn->setCheckable(true);
            radDiamBtn->setAutoRaise(true);
            radDiamBtn->setFixedSize(26, 26);
            radDiamBtn->setIconSize(QSize(16, 16));
            const bool isDiam = ui.rbDiameter->isChecked();
            radDiamBtn->setChecked(isDiam);
            radDiamBtn->setIcon(constraintTypeIcon(isDiam ? Sketcher::Diameter : Sketcher::Radius));
            radDiamBtn->setToolTip(
                isDiam ? tr("Diameter (click to switch to Radius)")
                       : tr("Radius (click to switch to Diameter)")
            );
            QObject::connect(
                radDiamBtn,
                &QToolButton::toggled,
                &dlg,
                [&ui, radDiamBtn, typeIconLabel](bool diamChecked) {
                    if (diamChecked) {
                        ui.rbDiameter->setChecked(true);
                    }
                    else {
                        ui.rbRadius->setChecked(true);
                    }
                    const auto nextType = diamChecked ? Sketcher::Diameter : Sketcher::Radius;
                    const QIcon ic = constraintTypeIcon(nextType);
                    radDiamBtn->setIcon(ic);
                    typeIconLabel->setPixmap(ic.pixmap(16, 16));
                    radDiamBtn->setToolTip(
                        diamChecked ? tr("Diameter (click to switch to Radius)")
                                    : tr("Radius (click to switch to Diameter)")
                    );
                }
            );
            topRow->addWidget(radDiamBtn);
        }

        // Icon-only Reference / Driving toggle synced bidirectionally with ui.cbDriving
        auto* refBtn = new QToolButton(pillHost);
        refBtn->setObjectName(QStringLiteral("datumReferenceBtn"));
        refBtn->setCheckable(true);
        refBtn->setAutoRaise(true);
        refBtn->setFixedSize(26, 26);
        refBtn->setIconSize(QSize(16, 16));
        refBtn->setIcon(Gui::BitmapFactory().iconFromTheme("Sketcher_Toggle_Constraint_Driving"));
        refBtn->setChecked(ui.cbDriving->isChecked());
        refBtn->setToolTip(tr("Toggle Reference (Driven) dimension"));
        QObject::connect(refBtn, &QToolButton::toggled, &dlg, [&ui](bool checked) {
            if (ui.cbDriving->isChecked() != checked) {
                ui.cbDriving->setChecked(checked);
            }
        });
        QObject::connect(ui.cbDriving, &QCheckBox::toggled, refBtn, [refBtn](bool checked) {
            QSignalBlocker guard(refBtn);
            refBtn->setChecked(checked);
        });
        topRow->addWidget(refBtn);

        // Icon-only Name tag toggle (keeps default pill ultra-compact single-row)
        auto* nameToggleBtn = new QToolButton(pillHost);
        nameToggleBtn->setObjectName(QStringLiteral("datumNameToggleBtn"));
        nameToggleBtn->setCheckable(true);
        nameToggleBtn->setAutoRaise(true);
        nameToggleBtn->setFixedSize(26, 26);
        nameToggleBtn->setIconSize(QSize(15, 15));
        nameToggleBtn->setIcon(makeNameTagIcon());
        nameToggleBtn->setChecked(initiallyShowName);
        nameToggleBtn->setToolTip(tr("Edit constraint name"));
        QObject::connect(nameToggleBtn, &QToolButton::toggled, &dlg, [&dlg, &ui](bool showName) {
            ui.name->setVisible(showName);
            dlg.adjustSize();
            if (showName) {
                ui.name->setFocus();
                ui.name->selectAll();
            }
            else {
                ui.labelEdit->setFocus();
            }
        });
        topRow->addWidget(nameToggleBtn);
    }

    pillLayout->addLayout(topRow);
    pillLayout->addWidget(ui.name);

    // Replace default layout margins so the floating pill wraps tightly around pillHost
    if (ui.verticalLayout) {
        ui.verticalLayout->setContentsMargins(0, 0, 0, 0);
        ui.verticalLayout->setSpacing(0);
        ui.verticalLayout->insertWidget(0, pillHost);
    }

    if (auto* floating = dynamic_cast<FloatingDatumDialog*>(&dlg)) {
        floating->bindInputWidgets(ui.labelEdit, ui.name);
    }

    dlg.setMinimumSize(0, 0);
    dlg.adjustSize();
}

int EditDatumDialog::exec(bool atCursor)
{
    // Return if constraint doesn't have editable value
    if (Constr->isDimensional()) {

        if (sketch->hasConflicts()) {
            Gui::TranslatedUserWarning(
                sketch,
                QObject::tr("Dimensional constraint"),
                QObject::tr(
                    "Not allowed to edit the datum because the "
                    "sketch contains conflicting constraints"
                )
            );
            return QDialog::Rejected;
        }

        Base::Quantity init_val;

        auto dlgPtr = createFloatingDialog(Gui::getMainWindow());
        QDialog& dlg = *dlgPtr;
        if (!ui_ins_datum) {
            ui_ins_datum.reset(new Ui_InsertDatum);
            ui_ins_datum->setupUi(&dlg);
        }
        double datum = Constr->getValue();

        ui_ins_datum->labelEdit->setEntryName(QByteArray("DatumValue"));
        if (Constr->Type == Sketcher::Angle) {
            datum = Base::toDegrees<double>(datum);
            dlg.setWindowTitle(tr("Insert Angle"));
            init_val.setUnit(Base::Unit::Angle);
            ui_ins_datum->label->setText(tr("Angle"));
            ui_ins_datum->labelEdit->setParamGrpPath(
                QByteArray("User parameter:BaseApp/History/SketcherAngle")
            );
        }
        else if (Constr->Type == Sketcher::Radius) {
            dlg.setWindowTitle(tr("Insert Radius"));
            init_val.setUnit(Base::Unit::Length);
            ui_ins_datum->label->setText(tr("Radius"));
            ui_ins_datum->labelEdit->setParamGrpPath(
                QByteArray("User parameter:BaseApp/History/SketcherLength")
            );
            ui_ins_datum->rbRadius->setChecked(true);
        }
        else if (Constr->Type == Sketcher::Diameter) {
            dlg.setWindowTitle(tr("Insert Diameter"));
            init_val.setUnit(Base::Unit::Length);
            ui_ins_datum->label->setText(tr("Diameter"));
            ui_ins_datum->labelEdit->setParamGrpPath(
                QByteArray("User parameter:BaseApp/History/SketcherLength")
            );
            ui_ins_datum->rbDiameter->setChecked(true);
        }
        else if (Constr->Type == Sketcher::Weight) {
            dlg.setWindowTitle(tr("Insert Weight"));
            ui_ins_datum->label->setText(tr("Weight"));
            ui_ins_datum->labelEdit->setParamGrpPath(
                QByteArray("User parameter:BaseApp/History/SketcherWeight")
            );
        }
        else if (Constr->Type == Sketcher::SnellsLaw) {
            dlg.setWindowTitle(tr("Refractive Index Ratio", "Constraint_SnellsLaw"));
            ui_ins_datum->label->setText(tr("Ratio n2/n1:", "Constraint_SnellsLaw"));
            ui_ins_datum->labelEdit->setParamGrpPath(
                QByteArray("User parameter:BaseApp/History/SketcherRefrIndexRatio")
            );
            ui_ins_datum->labelEdit->setSingleStep(0.05);
        }
        else {
            dlg.setWindowTitle(tr("Insert Length"));
            init_val.setUnit(Base::Unit::Length);
            ui_ins_datum->label->setText(tr("Length"));
            ui_ins_datum->labelEdit->setParamGrpPath(
                QByteArray("User parameter:BaseApp/History/SketcherLength")
            );
        }

        init_val.setValue(datum);

        ui_ins_datum->labelEdit->setValue(init_val);
        ui_ins_datum->labelEdit->pushToHistory();
        ui_ins_datum->labelEdit->selectNumber();
        ui_ins_datum->labelEdit->bind(sketch->Constraints.createPath(ConstrNbr));
        ui_ins_datum->name->setText(QString::fromStdString(Constr->Name));

        ui_ins_datum->cbDriving->setChecked(!Constr->isDriving);

        configureFloatingUi(
            dlg,
            *ui_ins_datum,
            Constr->Type,
            /*allowExtraControls=*/true,
            /*initiallyShowName=*/!Constr->Name.empty()
        );

        valueEdited = false;
        acceptedFromName = false;

        connect(ui_ins_datum->cbDriving, &QCheckBox::toggled, this, &EditDatumDialog::drivingToggled);
        connect(
            ui_ins_datum->labelEdit,
            qOverload<const Base::Quantity&>(&Gui::QuantitySpinBox::valueChanged),
            this,
            &EditDatumDialog::datumChanged
        );
        connect(
            ui_ins_datum->labelEdit,
            &Gui::QuantitySpinBox::showFormulaDialog,
            this,
            &EditDatumDialog::formEditorOpened
        );
        connect(ui_ins_datum->rbRadius, &QRadioButton::toggled, this, &EditDatumDialog::typeChanged);
        connect(&dlg, &QDialog::accepted, this, &EditDatumDialog::accepted);
        connect(&dlg, &QDialog::rejected, this, &EditDatumDialog::rejected);

        if (atCursor) {
            dlg.show();  // Ensure final compact pill size is computed before positioning
            dlg.adjustSize();
            const QSize sz = dlg.size();
            QRect bounds = dlg.parentWidget() ? dlg.parentWidget()->frameGeometry() : QRect();
            if (QScreen* screen = QGuiApplication::screenAt(QCursor::pos())) {
                bounds = bounds.isValid() ? bounds.intersected(screen->availableGeometry())
                                          : screen->availableGeometry();
            }
            const int xMin = bounds.left() + 10;
            const int yMin = bounds.top() + 10;
            const int xMax = std::max(xMin, bounds.right() - sz.width() - 10);
            const int yMax = std::max(yMin, bounds.bottom() - sz.height() - 10);
            // Offset slightly away from cursor so the hovered dimension text stays unobstructed
            const QPoint desired = QCursor::pos() + QPoint(14, -sz.height() / 2 - 12);
            const int x = std::clamp(desired.x(), xMin, xMax);
            const int y = std::clamp(desired.y(), yMin, yMax);
            dlg.move(x, y);
        }

        ui_ins_datum->labelEdit->setFocus();
        ui_ins_datum->labelEdit->selectNumber();

        return dlg.exec();
    }

    return QDialog::Rejected;
}

void EditDatumDialog::typeChanged(bool checked)
{
    Q_UNUSED(checked);
    if (Constr->Type != Sketcher::Radius && Constr->Type != Sketcher::Diameter) {
        return;
    }

    // Updates UI labels based on selection, but does NOT change value yet
    QWidget* dlg = ui_ins_datum->labelEdit->parentWidget();
    while (dlg && !dlg->isWindow()) {
        dlg = dlg->parentWidget();
    }
    if (ui_ins_datum->rbRadius->isChecked()) {
        ui_ins_datum->label->setText(tr("Radius"));
        if (dlg) {
            dlg->setWindowTitle(tr("Insert Radius"));
        }
    }
    else {
        ui_ins_datum->label->setText(tr("Diameter"));
        if (dlg) {
            dlg->setWindowTitle(tr("Insert Diameter"));
        }
    }
}

void EditDatumDialog::accepted()
{
    // Check if we need to swap Radius <-> Diameter
    if (Constr->Type == Sketcher::Radius && ui_ins_datum->rbDiameter->isChecked()) {
        Constr->Type = Sketcher::Diameter;
    }
    else if (Constr->Type == Sketcher::Diameter && ui_ins_datum->rbRadius->isChecked()) {
        Constr->Type = Sketcher::Radius;
    }

    if (auto* floating = dynamic_cast<FloatingDatumDialog*>(sender())) {
        acceptedFromName = floating->lastFocusedWasName();
    }

    const std::string pendingName = ui_ins_datum->name->text().trimmed().toStdString();
    const bool nameOnlyRename = acceptedFromName && !valueEdited && pendingName != Constr->Name;

    Base::Quantity newQuant = ui_ins_datum->labelEdit->value();
    if (!ui_ins_datum->cbDriving->isChecked() && !ui_ins_datum->labelEdit->hasExpression()
        && !valueEdited && !nameOnlyRename) {
        const Base::Quantity displayedQuant = ui_ins_datum->labelEdit->valueFromText(
            ui_ins_datum->labelEdit->text()
        );
        const bool isDimensionlessType = Constr->Type == Sketcher::SnellsLaw
            || Constr->Type == Sketcher::Weight;
        const bool unitCompatible = isDimensionlessType
            ? displayedQuant.isDimensionless()
            : (!displayedQuant.isDimensionless() && displayedQuant.getUnit() == newQuant.getUnit());
        if (displayedQuant.isValid() && unitCompatible) {
            newQuant = displayedQuant;
        }
    }

    if (Constr->Type == Sketcher::SnellsLaw || Constr->Type == Sketcher::Weight
        || !newQuant.isDimensionless()) {

        // save the value for the history
        ui_ins_datum->labelEdit->pushToHistory();

        double newDatum = newQuant.getValue();

        try {

            /*if (ui_ins_datum->cbDriving->isChecked() == Constr->isDriving) {
                Gui::cmdAppObjectArgs(sketch, "toggleDriving(%i)", ConstrNbr);
            }*/

            if (!ui_ins_datum->cbDriving->isChecked()) {
                if (ui_ins_datum->labelEdit->hasExpression()) {
                    ui_ins_datum->labelEdit->apply();
                }
                else {
                    auto unitString = newQuant.getUnit().getString();
                    unitString = Base::Tools::escapeQuotesFromString(unitString);

                    performAutoScale(newDatum);

                    Gui::cmdAppObjectArgs(
                        sketch,
                        "setDatum(%i,App.Units.Quantity('%.8g %s'))",
                        ConstrNbr,
                        newDatum,
                        unitString
                    );
                }
            }

            std::string constraintName = ui_ins_datum->name->text().trimmed().toStdString();
            std::string currConstraintName = sketch->Constraints[ConstrNbr]->Name;

            if (constraintName != currConstraintName
                && SketcherGui::checkConstraintName(sketch, constraintName)) {
                Gui::cmdAppObjectArgs(
                    sketch,
                    "renameConstraint(%d, u'%s')",
                    ConstrNbr,
                    constraintName.c_str()
                );
            }

            Gui::Command::commitCommand(transactionID);

            // THIS IS A WORK-AROUND NOT TO DELAY 0.19 RELEASE
            //
            // depsAreTouched is not returning true in this case:
            //  https://forum.freecad.org/viewtopic.php?f=3&t=55633&p=481061#p478477
            //
            // It appears related to a drastic change in how dependencies are calculated, see:
            //  https://forum.freecad.org/viewtopic.php?f=3&t=55633&p=481061#p481061
            //
            // This is NOT the solution, as there is no point in systematically executing the
            // ExpressionEngine on every dimensional constraint change. Just a quick fix to avoid
            // clearly unwanted behaviour in absence of time to actually fix the root cause.

            // if (sketch->noRecomputes && sketch->ExpressionEngine.depsAreTouched()) {
            sketch->ExpressionEngine.execute();
            sketch->solve();
            //}

            tryAutoRecompute(sketch);
            success = true;
        }
        catch (const Base::Exception& e) {
            Gui::NotifyUserError(sketch, QT_TRANSLATE_NOOP("Notifications", "Value Error"), e.what());

            Gui::Command::abortCommand(transactionID);

            if (sketch->noRecomputes) {  // if setdatum failed, it is highly likely that solver
                                         // information is invalid.
                sketch->solve();
            }
        }
    }
}

void EditDatumDialog::rejected()
{
    Gui::Command::abortCommand(transactionID);
    sketch->recomputeFeature();
}

bool EditDatumDialog::isSuccess()
{
    return success;
}

void EditDatumDialog::drivingToggled(bool state)
{
    if (state) {
        ui_ins_datum->labelEdit->setToLastUsedValue();
    }
    sketch->setDriving(ConstrNbr, !state);
    if (!sketch->noRecomputes) {  // if noRecomputes, solve() is already done by setDriving()
        sketch->solve();
    }
}

void EditDatumDialog::datumChanged()
{
    valueEdited = true;
    if (ui_ins_datum->labelEdit->text() != std::as_const(ui_ins_datum->labelEdit)->getHistory()[0]) {
        ui_ins_datum->cbDriving->setChecked(false);
    }
}

void EditDatumDialog::formEditorOpened(bool state)
{
    if (state) {
        ui_ins_datum->cbDriving->setChecked(false);
    }
}


// This function checks an object's visible flag recursively in a Gui::Document
// assuming that lastParent (if provided) is visible
bool isVisibleUpTo(App::DocumentObject* obj, Gui::Document* doc, App::DocumentObject* lastParent)
{
    while (obj && obj != lastParent) {
        auto parentviewprovider = doc->getViewProvider(obj);

        if (!parentviewprovider || !parentviewprovider->isVisible()) {
            return false;
        }
        obj = obj->getFirstParent();
    }
    return true;
}
bool hasVisualFeature(App::DocumentObject* obj, App::DocumentObject* rootObj, Gui::Document* doc)
{
    auto docObjects = doc->getDocument()->getObjects();
    for (auto object : docObjects) {

        // Presumably, the sketch that is being edited has visual features, but
        // that's not interesting
        if (object == obj) {
            continue;
        }

        // No need to continue analysis if the object's visible flag is down
        bool visible = isVisibleUpTo(object, doc, rootObj);
        if (!visible) {
            continue;
        }

        App::DocumentObject* link = object->getLinkedObject();
        if (link->getDocument() != doc->getDocument()) {
            Gui::Document* linkDoc = Gui::Application::Instance->getDocument(link->getDocument());
            if (linkDoc && hasVisualFeature(link, link, linkDoc)) {
                return true;
            }
            continue;
        }

        // Skip objects that are not of geometric nature
        if (!object->isDerivedFrom<App::GeoFeature>()) {
            continue;
        }

        // Skip datum objects
        if (object->isDerivedFrom<App::DatumElement>()) {
            continue;
        }

        // Skip container objects because getting their bounging box might
        // return a valid bounding box around annotations or datums
        if (object->hasExtension(App::GeoFeatureGroupExtension::getExtensionClassTypeId())) {
            continue;
        }

        // Get the bounding box of the object
        auto viewProvider = doc->getViewProvider(object);
        if (viewProvider && viewProvider->getBoundingBox().IsValid()) {
            return true;
        }
    }
    return false;
}

void EditDatumDialog::performAutoScale(double newDatum)
{
    const std::vector<Sketcher::Constraint*>& constraints = sketch->Constraints.getValues();
    for (auto* constr : constraints) {
        if (constr->Type == Sketcher::Group || constr->Type == Sketcher::Text) {
            // Do not attempt to scale if there's a group
            return;
        }
    }

    ParameterGrp::handle hGrp = App::GetApplication().GetParameterGroupByPath(
        "User parameter:BaseApp/Preferences/Mod/Sketcher/dimensioning"
    );
    long autoScaleMode = hGrp->GetInt(
        "AutoScaleMode",
        static_cast<int>(SketcherGui::AutoScaleMode::WhenNoScaleFeatureIsVisible)
    );

    // There is a single constraint in the sketch so it can
    // be used as a reference to scale the geometries around the origin
    // if there are external geometries, it is safe to assume that the sketch
    // was drawn with these geometries as scale references (use <= 2 because
    // the sketch axis are considered as external geometries)
    // if the sketch has blocked geometries, it is considered a scale indicator
    // and autoscale is not performed either
    if ((autoScaleMode == static_cast<int>(SketcherGui::AutoScaleMode::Always)
         || (autoScaleMode == static_cast<int>(SketcherGui::AutoScaleMode::WhenNoScaleFeatureIsVisible)
             && !hasVisualFeature(sketch, nullptr, Gui::Application::Instance->activeDocument())))
        && sketch->getExternalGeometryCount() <= 2 && !sketch->hasBlockConstraint()) {
        try {
            // Handle the case where multiple datum constraints are present but only one is scale
            // defining e.g. a bunch of angle constraints and a single length constraint
            int scaleDefiningConstraint = sketch->getSingleScaleDefiningConstraint();
            if (scaleDefiningConstraint != ConstrNbr) {
                return;
            }

            double oldDatum = sketch->getDatum(ConstrNbr);
            if (!std::isfinite(newDatum) || !std::isfinite(oldDatum)
                || std::abs(oldDatum) <= Precision::Confusion()) {
                return;
            }

            double scaleFactor = newDatum / oldDatum;
            if (!std::isfinite(scaleFactor) || scaleFactor <= Precision::Confusion()
                || std::abs(scaleFactor - 1.0) <= Precision::Confusion()) {
                return;
            }
            centerScale(scaleFactor);

            // Some constraints cannot be scaled so the actual datum constraint
            // might change index
            ConstrNbr = sketch->getSingleScaleDefiningConstraint();
        }
        catch (const Base::Exception& e) {
            Base::Console().error("Exception performing autoscale: {}\n", e.what());
        }
    }
}

#include "moc_EditDatumDialog.cpp"
