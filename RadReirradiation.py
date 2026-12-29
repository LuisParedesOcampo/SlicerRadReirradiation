import logging
import os
import re
import vtk
import ctk
import qt
import slicer
from slicer.ScriptedLoadableModule import *
from slicer.util import VTKObservationMixin


# ==========================================================
# 1. METADATOS DEL MÓDULO
# ==========================================================
class RadReirradiation(ScriptedLoadableModule):
    def __init__(self, parent):
        ScriptedLoadableModule.__init__(self, parent)
        self.parent.title = "RadReirradiation: Radiotherapy Reirradiation Analysis"
        self.parent.categories = ["Radiotherapy"]
        self.parent.dependencies = []
        self.parent.contributors = ["Luis Paredes (Clinical Medical Physicist, Cali, Colombia)"]
        self.parent.helpText = """
                <p>This module allows for re-irradiation analysis through 3D-EQD2 dose calculation, study alignment, and integrated dosimetric metrics.</p>

                <p><b>Step-by-step tutorial on GitHub:</b><br>
                <a href="https://github.com/LuisParedesOcampo/SlicerRadReirradiation">View Documentation & Guide</a></p>

                <p><b>Companion web calculator (RadComp):</b><br>
                For quick point-dose calculations (BED, EQD2 and cumulative re-irradiation dose), visit <a href="https://radcomp.reirradiation.workers.dev/">RadComp</a>.</p>
                """
        self.parent.acknowledgementText = """
                <p>Developed for the Medical Physics community.</p>
                <p>If you find this tool useful for your clinical practice or research, let's connect:<br>
                <a href="https://www.linkedin.com/in/lfparedes1">LinkedIn Profile (Luis Paredes)</a></p>
                """


# ==========================================================
# 2. INTERFAZ GRÁFICA (WIDGET / GUI)
# ==========================================================
class RadReirradiationWidget(ScriptedLoadableModuleWidget, VTKObservationMixin):
    def __init__(self, parent=None):
        ScriptedLoadableModuleWidget.__init__(self, parent)
        VTKObservationMixin.__init__(self)
        self.logic = None
        self._hidden_boost_a_node = None
        self._registered_boost_a_node = None
        # True while the RT1 CT and structures are in a manual position that the resampled dose does not have yet
        self._alignment_pending = False
        # Data for the PDF report: DVH as last shown, dose of the metrics and settings used for the EQD2
        self._dvh_report = None
        self._metrics_dose = None
        self._eqd2_setup = None
        # Registration method that produced the current resampled dose
        self._registration_description = None

    def setup(self):
        ScriptedLoadableModuleWidget.setup(self)
        self.logic = RadReirradiationLogic()

        # =========================================================================================================
        # PANEL 1: IMAGE REGISTRATION
        # ==========================================================================================================
        loadDataCollapsibleButton = ctk.ctkCollapsibleButton()
        loadDataCollapsibleButton.text = "1: Load Reirradiation Data"
        loadDataCollapsibleButton.collapsed = False
        self.layout.addWidget(loadDataCollapsibleButton)
        loadDataFormLayout = qt.QFormLayout(loadDataCollapsibleButton)
        # =======================================================
        # BOTONES DE CARGA DE DATOS (Panel 1)
        # =======================================================
        # Botón para iniciar un análisis nuevo: limpia escena, memoria e interfaz
        self.new_analysis_button = qt.QPushButton("New Analysis (Clear All Data)")
        self.new_analysis_button.setStyleSheet(
            "background-color: #7f8c8d; color: white; padding: 5px; font-weight: bold;")
        self.new_analysis_button.setToolTip(
            "Removes ALL data from the scene (CT, doses, structures, registrations, EQD2, DVH),\n"
            "frees memory and resets every panel. Use it before loading a new patient.")
        self.new_analysis_button.connect('clicked(bool)', self.onNewAnalysisClicked)
        loadDataFormLayout.addRow(self.new_analysis_button)

        # Fast loader: reads the DICOM database directly and loads only the chosen structures
        fast_load_layout = qt.QHBoxLayout()
        self.fast_load_button = qt.QPushButton("Fast Load: Select Data and Structures")
        self.fast_load_button.setStyleSheet(
            "background-color: #27ae60; color: white; padding: 5px; font-weight: bold;")
        self.fast_load_button.setToolTip(
            "Loads CT, dose and ONLY the structures you choose for RT1 and RT2, and assigns them automatically.\n"
            "Much of the DICOM loading time is spent building 3D surfaces for structures that are never used\n"
            "(body, couch, rings...).")
        self.fast_load_button.connect('clicked(bool)', self.onFastLoadClicked)
        self.add_structures_button = qt.QPushButton("Add Structures")
        self.add_structures_button.setStyleSheet("padding: 5px; font-weight: bold;")
        self.add_structures_button.setToolTip(
            "Adds structures that were left out in Fast Load, without reloading the patient.")
        self.add_structures_button.connect('clicked(bool)', self.onAddStructuresClicked)
        fast_load_layout.addWidget(self.fast_load_button, 7)
        fast_load_layout.addWidget(self.add_structures_button, 3)
        loadDataFormLayout.addRow(fast_load_layout)

        # Backup method: works with whatever is in the scene and does not depend on Fast Load
        self.manual_load_button = qt.QPushButton("Load Data: Manual-match")
        self.manual_load_button.setStyleSheet(
            "background-color: #e67e22; color: white; padding: 5px; font-weight: bold;")
        self.manual_load_button.setToolTip(
            "Backup method if Fast Load cannot read your data.\n"
            "Load the files from the DICOM module (or open a saved scene), click here and assign each CT, dose\n"
            "and structure set by hand.")
        self.manual_load_button.connect('clicked(bool)', self.onManualLoadClicked)
        loadDataFormLayout.addRow(self.manual_load_button)
        self._manual_patient_name = None  # Only set while Manual-match is active

        # =======================================================
        # GRUPO 1: DATOS PREVIOS (MÓVILES) -> Etiqueta "PREV"
        # =======================================================
        self.rt1_groupBox = qt.QGroupBox("RT1: Previous Treatment (Moving)")  # <-- Agregamos self.
        self.rt1_groupBox.setStyleSheet("QGroupBox { font-weight: bold; }")
        rt1_layout = qt.QFormLayout(self.rt1_groupBox)  # <-- Cambiamos aquí también

        self.moving_ct_selector = slicer.qMRMLNodeComboBox()
        self.moving_ct_selector.nodeTypes = ["vtkMRMLScalarVolumeNode"]
        self.moving_ct_selector.addAttribute("vtkMRMLScalarVolumeNode", "StudyRole", "PREV")
        self.moving_ct_selector.addAttribute("vtkMRMLScalarVolumeNode", "RadReirradiationRole", "PREV_CT")
        self.moving_ct_selector.setMRMLScene(slicer.mrmlScene)
        rt1_layout.addRow("CT Volume: ", self.moving_ct_selector)

        self.moving_dose_selector = slicer.qMRMLNodeComboBox()
        self.moving_dose_selector.nodeTypes = ["vtkMRMLScalarVolumeNode"]
        self.moving_dose_selector.addAttribute("vtkMRMLScalarVolumeNode", "StudyRole", "PREV")
        self.moving_dose_selector.addAttribute("vtkMRMLScalarVolumeNode", "RadReirradiationRole", "PREV_DOSE")
        self.moving_dose_selector.showChildNodeTypes = True
        self.moving_dose_selector.setMRMLScene(slicer.mrmlScene)
        rt1_layout.addRow("Dose (RTDOSE): ", self.moving_dose_selector)

        self.moving_rtstruct_selector = slicer.qMRMLNodeComboBox()
        self.moving_rtstruct_selector.nodeTypes = ["vtkMRMLSegmentationNode"]
        self.moving_rtstruct_selector.addAttribute("vtkMRMLSegmentationNode", "StudyRole", "PREV")
        self.moving_rtstruct_selector.addAttribute("vtkMRMLSegmentationNode", "RadReirradiationRole", "PREV_RS")
        self.moving_rtstruct_selector.noneEnabled = True
        self.moving_rtstruct_selector.setMRMLScene(slicer.mrmlScene)
        rt1_layout.addRow("Structures (RTSTRUCT): ", self.moving_rtstruct_selector)

        # SpinBox for fractions_a (RT1)
        self.fractions_a_spinbox = qt.QSpinBox()
        self.fractions_a_spinbox.setValue(25)
        self.fractions_a_spinbox.setMaximum(100)
        self.fractions_a_spinbox.setStyleSheet("background-color: #fdf2e9; color: black; font-weight: normal;")
        self.fractions_a_spinbox.setToolTip("Number of fractions delivered in the previous treatment.")
        rt1_layout.addRow("Fractions Delivered: ", self.fractions_a_spinbox)

        # =======================================================
        # BOOST SECUENCIAL RT1 (Oculto por defecto)
        # =======================================================
        self.boost_a_checkbox = qt.QCheckBox("Add Sequential Boost (Shares CT and RTSTRUCT)")
        self.boost_a_checkbox.setStyleSheet("color: #2980b9; font-weight: bold; margin-top: 5px;")
        rt1_layout.addRow(self.boost_a_checkbox)

        self.moving_boost_dose_selector = slicer.qMRMLNodeComboBox()
        self.moving_boost_dose_selector.nodeTypes = ["vtkMRMLScalarVolumeNode"]
        self.moving_boost_dose_selector.addAttribute("vtkMRMLScalarVolumeNode", "VolumeType", "DOSE")
        self.moving_boost_dose_selector.selectNodeUponCreation = True
        self.moving_boost_dose_selector.noneEnabled = True
        self.moving_boost_dose_selector.showHidden = False
        self.moving_boost_dose_selector.showChildNodeTypes = True
        self.moving_boost_dose_selector.setMRMLScene(slicer.mrmlScene)

        self.boost_a_dose_label = qt.QLabel("Boost Dose (RTDOSE):")
        rt1_layout.addRow(self.boost_a_dose_label, self.moving_boost_dose_selector)

        self.fractions_boost_a_spinbox = qt.QSpinBox()
        self.fractions_boost_a_spinbox.setValue(0)
        self.fractions_boost_a_spinbox.setMaximum(100)
        self.fractions_boost_a_spinbox.setStyleSheet("background-color: #ebf5fb; color: black; font-weight: normal;")
        self.boost_a_fx_label = qt.QLabel("Boost Fractions Delivered:")
        rt1_layout.addRow(self.boost_a_fx_label, self.fractions_boost_a_spinbox)

        # Estado inicial oculto
        self.boost_a_dose_label.hide()
        self.moving_boost_dose_selector.hide()
        self.boost_a_fx_label.hide()
        self.fractions_boost_a_spinbox.hide()

        def toggleBoostA(is_checked):
            self.boost_a_dose_label.setVisible(is_checked)
            self.moving_boost_dose_selector.setVisible(is_checked)
            self.boost_a_fx_label.setVisible(is_checked)
            self.fractions_boost_a_spinbox.setVisible(is_checked)
            if not is_checked:
                self.moving_boost_dose_selector.setCurrentNode(None)

        self.boost_a_checkbox.connect('toggled(bool)', toggleBoostA)

        loadDataFormLayout.addRow(self.rt1_groupBox)

        # =======================================================
        # GRUPO 2: DATOS ACTUALES (FIJOS) -> Etiqueta "CURR"
        # =======================================================
        self.rt2_groupBox = qt.QGroupBox("RT2: Current Plan (Fixed)")  # <-- Agregamos self.
        self.rt2_groupBox.setStyleSheet("QGroupBox { font-weight: bold; }")
        rt2_layout = qt.QFormLayout(self.rt2_groupBox)  # <-- Cambiamos aquí también

        self.fixed_ct_selector = slicer.qMRMLNodeComboBox()
        self.fixed_ct_selector.nodeTypes = ["vtkMRMLScalarVolumeNode"]
        self.fixed_ct_selector.addAttribute("vtkMRMLScalarVolumeNode", "StudyRole", "CURR")
        self.fixed_ct_selector.addAttribute("vtkMRMLScalarVolumeNode", "RadReirradiationRole", "CURR_CT")
        self.fixed_ct_selector.setMRMLScene(slicer.mrmlScene)
        rt2_layout.addRow("CT Volume: ", self.fixed_ct_selector)

        self.fixed_dose_selector = slicer.qMRMLNodeComboBox()
        self.fixed_dose_selector.nodeTypes = ["vtkMRMLScalarVolumeNode"]
        self.fixed_dose_selector.addAttribute("vtkMRMLScalarVolumeNode", "StudyRole", "CURR")
        self.fixed_dose_selector.addAttribute("vtkMRMLScalarVolumeNode", "RadReirradiationRole", "CURR_DOSE")
        self.fixed_dose_selector.showChildNodeTypes = True
        self.fixed_dose_selector.setMRMLScene(slicer.mrmlScene)
        rt2_layout.addRow("Dose (RTDOSE): ", self.fixed_dose_selector)

        self.fixed_rtstruct_selector = slicer.qMRMLNodeComboBox()
        self.fixed_rtstruct_selector.nodeTypes = ["vtkMRMLSegmentationNode"]
        self.fixed_rtstruct_selector.addAttribute("vtkMRMLSegmentationNode", "StudyRole", "CURR")
        self.fixed_rtstruct_selector.addAttribute("vtkMRMLSegmentationNode", "RadReirradiationRole", "CURR_RS")
        self.fixed_rtstruct_selector.noneEnabled = True
        self.fixed_rtstruct_selector.setMRMLScene(slicer.mrmlScene)
        rt2_layout.addRow("Structures (RTSTRUCT): ", self.fixed_rtstruct_selector)

        # ---  Fracciones integradas al contexto del plan actual ---
        self.fractions_b_spinbox = qt.QSpinBox()
        self.fractions_b_spinbox.setValue(10)
        self.fractions_b_spinbox.setMaximum(100)
        self.fractions_b_spinbox.setStyleSheet("background-color: #fdf2e9; color: black; font-weight: normal;")
        self.fractions_b_spinbox.setToolTip("Number of fractions planned for the current treatment.")
        rt2_layout.addRow("Fractions Planned: ", self.fractions_b_spinbox)

        # =======================================================
        # BOOST SECUENCIAL RT2 (Oculto por defecto)
        # =======================================================
        self.boost_b_checkbox = qt.QCheckBox("Add Sequential Boost (Shares CT and RTSTRUCT)")
        self.boost_b_checkbox.setStyleSheet("color: #27ae60; font-weight: bold; margin-top: 5px;")
        rt2_layout.addRow(self.boost_b_checkbox)

        self.fixed_boost_dose_selector = slicer.qMRMLNodeComboBox()
        self.fixed_boost_dose_selector.nodeTypes = ["vtkMRMLScalarVolumeNode"]
        self.fixed_boost_dose_selector.addAttribute("vtkMRMLScalarVolumeNode", "VolumeType", "DOSE")
        self.fixed_boost_dose_selector.selectNodeUponCreation = True
        self.fixed_boost_dose_selector.noneEnabled = True
        self.fixed_boost_dose_selector.showHidden = False
        self.fixed_boost_dose_selector.showChildNodeTypes = True
        self.fixed_boost_dose_selector.setMRMLScene(slicer.mrmlScene)

        self.boost_b_dose_label = qt.QLabel("Boost Dose (RTDOSE):")
        rt2_layout.addRow(self.boost_b_dose_label, self.fixed_boost_dose_selector)

        self.fractions_boost_b_spinbox = qt.QSpinBox()
        self.fractions_boost_b_spinbox.setValue(0)
        self.fractions_boost_b_spinbox.setMaximum(100)
        self.fractions_boost_b_spinbox.setStyleSheet("background-color: #e9f7ef; color: black; font-weight: normal;")
        self.boost_b_fx_label = qt.QLabel("Boost Fractions Planned:")
        rt2_layout.addRow(self.boost_b_fx_label, self.fractions_boost_b_spinbox)

        # Estado inicial oculto
        self.boost_b_dose_label.hide()
        self.fixed_boost_dose_selector.hide()
        self.boost_b_fx_label.hide()
        self.fractions_boost_b_spinbox.hide()

        def toggleBoostB(is_checked):
            self.boost_b_dose_label.setVisible(is_checked)
            self.fixed_boost_dose_selector.setVisible(is_checked)
            self.boost_b_fx_label.setVisible(is_checked)
            self.fractions_boost_b_spinbox.setVisible(is_checked)
            if not is_checked:
                self.fixed_boost_dose_selector.setCurrentNode(None)

        self.boost_b_checkbox.connect('toggled(bool)', toggleBoostB)

        loadDataFormLayout.addRow(self.rt2_groupBox)

        # Conexiones para que el visualizador del Panel 2 se actualice solo
        self.fixed_rtstruct_selector.connect("currentNodeChanged(vtkMRMLNode*)", self.updateVisualizationSelector)
        self.moving_rtstruct_selector.connect("currentNodeChanged(vtkMRMLNode*)", self.updateVisualizationSelector)

        #==================================================================================================================
        #        Pre-Alignment, Image Registration and Dose resample
        #==================================================================================================================
        preAlignCollapsibleButton = ctk.ctkCollapsibleButton()
        preAlignCollapsibleButton.text = "2: Pre-Alignment, Image Registration and Dose resample "
        self.layout.addWidget(preAlignCollapsibleButton)
        preAlignLayout = qt.QFormLayout(preAlignCollapsibleButton)

        # Botón de teletransporte
        self.centerButton = qt.QPushButton("Auto-Center CTs")
        self.centerButton.toolTip = "Teleports the Moving CT to the Fixed CT center before manual adjustment."
        self.centerButton.setStyleSheet("background-color: #0078D7; color: white; font-weight: bold; padding: 5px;")
        preAlignLayout.addRow(self.centerButton)

        # Sliders (barras deslizadoras)
        self.sliderX = ctk.ctkSliderWidget()
        self.sliderX.minimum, self.sliderX.maximum, self.sliderX.value = -300, 300, 0
        self.sliderX.suffix = " mm"
        self.sliderX.enabled = False
        preAlignLayout.addRow("Right/Left (X):", self.sliderX)

        self.sliderY = ctk.ctkSliderWidget()
        self.sliderY.minimum, self.sliderY.maximum, self.sliderY.value = -300, 300, 0
        self.sliderY.suffix = " mm"
        self.sliderY.enabled = False
        preAlignLayout.addRow("Ant/Post (Y):", self.sliderY)

        self.sliderZ = ctk.ctkSliderWidget()
        self.sliderZ.minimum, self.sliderZ.maximum, self.sliderZ.value = -400, 400, 0
        self.sliderZ.suffix = " mm"
        self.sliderZ.enabled = False
        preAlignLayout.addRow("Sup/Inf (Z):", self.sliderZ)

        # Variables de control
        self.manual_transform_node = None
        self.base_translation = [0.0, 0.0, 0.0]

        # --- NUEVO: Control Manual Exclusivo y Rotación Avanzada ---

        # 1. Casilla para Forzar Solo Alineación Manual (Manual Override)
        self.manual_only_checkbox = qt.QCheckBox("Use Manual Alignment Only (Disable Auto-Registration)")
        self.manual_only_checkbox.setChecked(False)
        self.manual_only_checkbox.setToolTip(
            "If checked, the algorithm will be bypassed, and only dose resampling will be applied using your manual alignment.")
        self.manual_only_checkbox.setStyleSheet(
            "font-weight: bold; color: #d35400;")  # Color naranja para advertencia visual
        preAlignLayout.addRow(self.manual_only_checkbox)

        # 2. Casilla de Revelación Progresiva para Rotación
        self.advanced_rotation_checkbox = qt.QCheckBox("Advanced: Enable Rotation")
        self.advanced_rotation_checkbox.setChecked(False)
        self.advanced_rotation_checkbox.setEnabled(False)
        preAlignLayout.addRow(self.advanced_rotation_checkbox)

        # 3. Sliders de Rotación (Nacen ocultos usando .hide())
        self.sliderPitch = ctk.ctkSliderWidget()
        self.sliderPitch.minimum, self.sliderPitch.maximum, self.sliderPitch.value = -180, 180, 0
        self.sliderPitch.suffix = " °"
        self.sliderPitch.enabled = False
        self.sliderPitch.hide()
        preAlignLayout.addRow("Pitch (X-axis):", self.sliderPitch)

        self.sliderRoll = ctk.ctkSliderWidget()
        self.sliderRoll.minimum, self.sliderRoll.maximum, self.sliderRoll.value = -180, 180, 0
        self.sliderRoll.suffix = " °"
        self.sliderRoll.enabled = False
        self.sliderRoll.hide()
        preAlignLayout.addRow("Roll (Y-axis):", self.sliderRoll)

        self.sliderYaw = ctk.ctkSliderWidget()
        self.sliderYaw.minimum, self.sliderYaw.maximum, self.sliderYaw.value = -180, 180, 0
        self.sliderYaw.suffix = " °"
        self.sliderYaw.enabled = False
        self.sliderYaw.hide()
        preAlignLayout.addRow("Yaw (Z-axis):", self.sliderYaw)

        # Conectar los botones y barras a las funciones
        self.centerButton.connect('clicked(bool)', self.onCenterButtonClicked)
        self.sliderX.connect('valueChanged(double)', self.onSliderValueChanged)
        self.sliderY.connect('valueChanged(double)', self.onSliderValueChanged)
        self.sliderZ.connect('valueChanged(double)', self.onSliderValueChanged)

        self.sliderPitch.connect('valueChanged(double)', self.onSliderValueChanged)
        self.sliderRoll.connect('valueChanged(double)', self.onSliderValueChanged)
        self.sliderYaw.connect('valueChanged(double)', self.onSliderValueChanged)

        # Conectar las nuevas casillas a la lógica de la interfaz
        self.advanced_rotation_checkbox.connect('toggled(bool)', self.onAdvancedRotationToggled)
        self.manual_only_checkbox.connect('toggled(bool)', self.onManualOnlyToggled)

        # Region of interest of the automatic registration
        self.roi_checkbox = qt.QCheckBox("Limit Registration to a Region of Interest (ROI)")
        self.roi_checkbox.setChecked(False)
        self.roi_checkbox.setToolTip(
            "Shows a box on the current CT. The rigid registration is refined using only the anatomy inside it, and\n"
            "the deformable registration only changes the anatomy inside it (it fades out smoothly around the box).\n"
            "Drag the handles of the box in the slice views to adjust it. The box is hidden when the registration\n"
            "finishes and shown again with Auto-Center CTs.")
        preAlignLayout.addRow(self.roi_checkbox)

        self.roi_widget = qt.QWidget()
        roi_layout = qt.QHBoxLayout(self.roi_widget)
        roi_layout.setContentsMargins(20, 0, 0, 0)
        self.roi_fit_button = qt.QPushButton("Fit Box to Structure...")
        self.roi_fit_button.setToolTip(
            "Places the box around one of the loaded structures plus the margin. The PTVs of RT2 (current) are\n"
            "listed first. The structures do not need to be visible.")
        self.roi_fit_menu = qt.QMenu(self.roi_fit_button)
        self.roi_fit_menu.setStyleSheet("QMenu { menu-scrollable: 1; }")
        self.roi_fit_rt1_menu = qt.QMenu("RT1 (Previous)", self.roi_fit_menu)
        self.roi_fit_rt1_menu.setStyleSheet("QMenu { menu-scrollable: 1; }")
        self.roi_fit_button.setMenu(self.roi_fit_menu)
        self.roi_margin_spinbox = qt.QSpinBox()
        self.roi_margin_spinbox.setRange(0, 100)
        self.roi_margin_spinbox.setSingleStep(5)
        self.roi_margin_spinbox.setValue(30)
        self.roi_margin_spinbox.setSuffix(" mm")
        roi_layout.addWidget(self.roi_fit_button, 1)
        roi_layout.addWidget(qt.QLabel("Margin:"))
        roi_layout.addWidget(self.roi_margin_spinbox)
        self.roi_widget.hide()
        preAlignLayout.addRow(self.roi_widget)
        self.roi_node = None
        self.roi_checkbox.connect('toggled(bool)', self.onRoiToggled)
        # The list is built when it is opened, so it always has the structures loaded at that moment
        self.roi_fit_menu.connect('aboutToShow()', self._updateRoiFitMenu)

        # Quality of the automatic registration
        self.quality_combobox = qt.QComboBox()
        for label, key in (("Fast (preview or old computers)", "fast"), ("Standard (recommended)", "standard"),
                           ("High (powerful workstations)", "high")):
            self.quality_combobox.addItem(label, key)
        self.quality_combobox.setCurrentIndex(1)
        self.quality_combobox.setToolTip(
            "Resolution used to calculate the registration. The result depends on this option and not on the\n"
            "computer: a slower computer only takes longer.")
        preAlignLayout.addRow("Registration Quality:", self.quality_combobox)

        # Casilla para Registro Afín (Escala y Cizalladura)
        self.affine_checkbox = qt.QCheckBox("Enable Affine Transform")
        self.affine_checkbox.setChecked(False)
        self.affine_checkbox.setToolTip(
            "It adds scale and shear (12 degrees of freedom). Only for calibration differences between CTs.")
        preAlignLayout.addRow(self.affine_checkbox)

        # Casilla para Registro Deformable
        self.deformable_checkbox = qt.QCheckBox(
            "Enable Deformable Registration")
        self.deformable_checkbox.setChecked(False)
        self.deformable_checkbox.setToolTip(
            "First calculate Rigid, then apply Deformable. Always check the result visually before using the dose.")
        preAlignLayout.addRow(self.deformable_checkbox)

        # Botón Azul de Registro
        self.registerButton = qt.QPushButton("Auto-Registration and Dose Resample")
        self.registerButton.toolTip = (
            "Registers the previous CT automatically and resamples its dose.\n"
            "If the sliders were moved after Auto-Center, the registration starts from that position.\n"
            "Otherwise it looks for the best initial position by itself.")
        self.registerButton.setStyleSheet("background-color: #2196F3; color: white; font-weight: bold;")
        preAlignLayout.addRow(self.registerButton)

        # Connect Register button to function
        self.registerButton.connect('clicked(bool)', self.onRegisterButton)

        # =======================================================
        #  RESULTADO DEL RESAMPLEO (Dosis para calcular)
        # =======================================================
        resampled_groupBox = qt.QGroupBox("Registered and Resampled Dose Volumes")
        resampled_groupBox.setStyleSheet("QGroupBox { font-weight: bold; }")
        resampled_layout = qt.QFormLayout(resampled_groupBox)

        self.dose_a_selector = slicer.qMRMLNodeComboBox()
        self.dose_a_selector.nodeTypes = ["vtkMRMLScalarVolumeNode"]
        self.dose_a_selector.selectNodeUponCreation = False
        self.dose_a_selector.addEnabled = False
        self.dose_a_selector.removeEnabled = False
        self.dose_a_selector.noneEnabled = True
        self.dose_a_selector.showHidden = False
        self.dose_a_selector.showChildNodeTypes = True
        # Only doses are listed, and nothing is selected until the registration (or the user) assigns them
        self.dose_a_selector.addAttribute("vtkMRMLScalarVolumeNode", self.logic.DOSE_INPUT_ATTRIBUTE, "True")
        self.dose_a_selector.setMRMLScene(slicer.mrmlScene)
        self.dose_a_selector.setToolTip("Verify the dose matrix for the Previous Radiation Course (Resampled).")
        resampled_layout.addRow("RD Previous (Resampled): ", self.dose_a_selector)

        self.dose_b_selector = slicer.qMRMLNodeComboBox()
        self.dose_b_selector.nodeTypes = ["vtkMRMLScalarVolumeNode"]
        self.dose_b_selector.selectNodeUponCreation = False
        self.dose_b_selector.addEnabled = False
        self.dose_b_selector.removeEnabled = False
        self.dose_b_selector.noneEnabled = True
        self.dose_b_selector.showHidden = False
        self.dose_b_selector.showChildNodeTypes = True
        # Only doses are listed, and nothing is selected until the registration (or the user) assigns them
        self.dose_b_selector.addAttribute("vtkMRMLScalarVolumeNode", self.logic.DOSE_INPUT_ATTRIBUTE, "True")
        self.dose_b_selector.setMRMLScene(slicer.mrmlScene)
        self.dose_b_selector.setToolTip("Verify the dose matrix for the Current Planned Course.")
        resampled_layout.addRow("RD Planned (Current): ", self.dose_b_selector)

        preAlignLayout.addRow(resampled_groupBox)
        # ===========================================================================================================
        # PANEL 3: ESTRUCTURAS Y VISUALIZACIÓN
        # ===========================================================================================================
        structuresCollapsibleButton = ctk.ctkCollapsibleButton()
        structuresCollapsibleButton.text = "3: Structures Visualization, Biological Configuration and EQD2 Calculations"
        self.layout.addWidget(structuresCollapsibleButton)
        structuresFormLayout = qt.QFormLayout(structuresCollapsibleButton)

        # 1. Selector del RTSTRUCT (Nodos de Segmentación)
        self.rtstruct_selector = slicer.qMRMLNodeComboBox()
        self.rtstruct_selector.nodeTypes = ["vtkMRMLSegmentationNode"]  # Filtra solo RTSTRUCTs
        self.rtstruct_selector.selectNodeUponCreation = True
        self.rtstruct_selector.addEnabled = False
        self.rtstruct_selector.removeEnabled = False
        self.rtstruct_selector.noneEnabled = True
        self.rtstruct_selector.showHidden = False
        self.rtstruct_selector.showChildNodeTypes = False
        self.rtstruct_selector.setMRMLScene(slicer.mrmlScene)
        self.rtstruct_selector.setToolTip("Selecciona el conjunto de estructuras (RTSTRUCT) a visualizar.")

        # =======================================================
        # MAGIA DE FILTRADO: Exigir la etiqueta de RadReirradiation
        # =======================================================
        self.rtstruct_selector.addAttribute("vtkMRMLSegmentationNode", "RadReirradiationUse", "True")

        structuresFormLayout.addRow("Select Structures set: ", self.rtstruct_selector)

        # --- VISIBILITY BUTTONS: each one shows or hides its structures, depending on what is visible now ---
        visibilityLayout = qt.QHBoxLayout()
        self.visibility_buttons = {}
        for key in self._STRUCTURE_GROUPS:
            button = qt.QPushButton()
            button.setToolTip("Only visible structures are included in the roles table, the metrics and the DVH.")
            button.connect('clicked(bool)', lambda checked=False, key=key: self.onToggleStructures(key))
            visibilityLayout.addWidget(button)
            self.visibility_buttons[key] = button
        structuresFormLayout.addRow(visibilityLayout)
        structuresFormLayout.addRow(qt.QLabel("Slice views: RT1 (Previous) = dashed contours, RT2 (Current) = solid contours"))
        self._observed_display_nodes = []
        self._dashed_contours = _DashedContours()

        # 2. Inyectar la Tabla Nativa de Segmentos de Slicer
        self.segments_table = slicer.qMRMLSegmentsTableView()
        self.segments_table.setMRMLScene(slicer.mrmlScene)
        structuresFormLayout.addRow(self.segments_table)

        # 3. Conectar el selector con la tabla
        self.rtstruct_selector.connect("currentNodeChanged(vtkMRMLNode*)", self.onRTStructSelected)

        # (Aquí termina tu código del Panel 2)
        # 3. Conectar el selector con la tabla
        self.rtstruct_selector.connect("currentNodeChanged(vtkMRMLNode*)", self.onRTStructSelected)

        # ==========================================================
        # PANEL 2.1: CONFIGURACIÓN BIOLÓGICA Y ASIGNACIÓN DE ROLES
        # ==========================================================
        bioCollapsibleButton = ctk.ctkCollapsibleButton()
        bioCollapsibleButton.text = "3.1: Biological Configuration"
        self.layout.addWidget(bioCollapsibleButton)
        bioFormLayout = qt.QFormLayout(bioCollapsibleButton)

        # --- BOTÓN DE EMBUDO ---
        # Le agregamos una acción clara al texto y un icono visual
        self.load_bio_button = qt.QPushButton("⚙️ Generate / Update Biological Roles Table")
        self.load_bio_button.setStyleSheet("""
            QPushButton {
                background-color: #2980b9; 
                color: white; 
                font-weight: bold; 
                font-size: 13px;
                padding: 12px;
                margin-top: 10px;
                margin-bottom: 5px;
                border-radius: 6px;
            }
            QPushButton:hover {
                background-color: #1a5276;
            }
        """)
        self.load_bio_button.setToolTip(
            "Carga solo las estructuras que dejaste con el 'ojito' encendido en los paneles superiores.")
        bioFormLayout.addRow(self.load_bio_button)

        # --- TABLA PURA DE ROLES (Qt) ---
        self.bio_table = qt.QTableWidget()
        self.bio_table.setColumnCount(5)  # <-- CAMBIO A 5 COLUMNAS
        self.bio_table.setHorizontalHeaderLabels(
            ["Structure Name", "Role", "α/β Ratio (Gy)","Recovery (%)", "Overlap Priority"])  # <-- SE AGREGA ALFA/BETA

        # Estética de la tabla
        self.bio_table.verticalHeader().setVisible(False)
        self.bio_table.setMinimumHeight(180)

        # Ajuste proporcional de las columnas para una mejor visualización clínica
        header = self.bio_table.horizontalHeader()
        header.setSectionResizeMode(0, qt.QHeaderView.Stretch)  # Nombre de la estructura (Se estira para nombres largos)
        header.setSectionResizeMode(1, qt.QHeaderView.ResizeToContents)  # Rol (Se ajusta al texto)
        header.setSectionResizeMode(2, qt.QHeaderView.ResizeToContents)  # Alfa/Beta (Se ajusta a la caja numérica)
        header.setSectionResizeMode(3, qt.QHeaderView.ResizeToContents)  # Recuperación %
        header.setSectionResizeMode(4, qt.QHeaderView.Stretch)  # Prioridad (Se estira para balancear la tabla)

        bioFormLayout.addRow(self.bio_table)

        # Conectamos el botón a nuestra nueva función
        self.load_bio_button.connect('clicked(bool)', self.onLoadStructuresForBiology)
        # =========================================================================================================
        # PANEL 3.2: EXECUTE EQD2 CALCULATION
        # =========================================================================================================
        parametersCollapsibleButton = ctk.ctkCollapsibleButton()
        parametersCollapsibleButton.text = "3.2: Execute EQD2 Accumulation"
        self.layout.addWidget(parametersCollapsibleButton)
        parametersFormLayout = qt.QFormLayout(parametersCollapsibleButton)

        # Output Volume Name (Sin subgrupos, directo al layout)
        self.output_name_input = qt.QLineEdit()
        self.output_name_input.setPlaceholderText("Optional: Custom name for the new volume...")
        self.output_name_input.setToolTip("If you leave it blank, it will use the default name.")
        parametersFormLayout.addRow("Output Dose Name: ", self.output_name_input)

        # =======================================================
        # BOTÓN DE CÁLCULO MAESTRO
        # =======================================================
        self.applyButton = qt.QPushButton("Calculate Cumulative EQD2 Dose")
        self.applyButton.toolTip = "Execute the voxel-by-voxel BED/EQD2 accumulation."
        self.applyButton.setStyleSheet("""
                    QPushButton {
                        background-color: #4CAF50; 
                        color: white; 
                        font-weight: bold; 
                        padding: 12px;
                        font-size: 14px;
                        border-radius: 6px;
                        margin-top: 10px;
                        margin-bottom: 5px;
                    }
                    QPushButton:hover {
                        background-color: #45a049;
                    }
                """)
        parametersFormLayout.addRow(self.applyButton)

        # Connect button to function
        self.applyButton.connect('clicked(bool)', self.onApplyButton)

        # ==========================================================
        # 3.2.1 CONTROL DEL COLORWASH DE DOSIS EQD2 (ESTILO ECLIPSE)
        # ==========================================================
        colorwashGroupBox = ctk.ctkCollapsibleGroupBox()
        colorwashGroupBox.title = "Dose Colorwash (Summed EQD2)"
        parametersFormLayout.addRow(colorwashGroupBox)
        colorwashFormLayout = qt.QFormLayout(colorwashGroupBox)

        # Slider doble: rango mínimo / máximo visible del colorwash (Gy)
        self.cw_range_widget = ctk.ctkRangeWidget()
        self.cw_range_widget.decimals = 1
        self.cw_range_widget.singleStep = 0.1
        self.cw_range_widget.minimum = 0.0
        self.cw_range_widget.maximum = 100.0
        self.cw_range_widget.setValues(2.0, 100.0)
        self.cw_range_widget.suffix = " Gy"
        self.cw_range_widget.setToolTip(
            "Lower handle: dose below this value is hidden (no color).\n"
            "Upper handle: dose mapped to the hottest color (red).")
        colorwashFormLayout.addRow("Dose range (Gy): ", self.cw_range_widget)

        # Opacidad del colorwash sobre el CT
        self.cw_opacity_slider = ctk.ctkSliderWidget()
        self.cw_opacity_slider.decimals = 2
        self.cw_opacity_slider.singleStep = 0.05
        self.cw_opacity_slider.minimum = 0.0
        self.cw_opacity_slider.maximum = 1.0
        self.cw_opacity_slider.value = 0.4
        colorwashFormLayout.addRow("Opacity: ", self.cw_opacity_slider)

        # Qué hacer con la dosis por encima del máximo
        self.cw_hide_above_checkbox = qt.QCheckBox("Hide dose above max (instead of showing it in red)")
        self.cw_hide_above_checkbox.checked = False
        self.cw_hide_above_checkbox.setToolTip(
            "Useful in brachytherapy to hide the hot spots around the sources.")
        colorwashFormLayout.addRow(self.cw_hide_above_checkbox)

        # Dosis de referencia (prescripción) para los ajustes rápidos
        self.cw_reference_spinbox = qt.QDoubleSpinBox()
        self.cw_reference_spinbox.setRange(0.0, 1000.0)
        self.cw_reference_spinbox.setDecimals(2)
        self.cw_reference_spinbox.setSingleStep(1.0)
        self.cw_reference_spinbox.setValue(0.0)
        self.cw_reference_spinbox.setSuffix(" Gy")
        self.cw_reference_spinbox.setToolTip(
            "Reference (prescription) dose in EQD2 Gy, used by the '% of Rx' and 'Brachy' presets.")
        colorwashFormLayout.addRow("Reference dose (EQD2): ", self.cw_reference_spinbox)

        # Porcentajes editables para el preset "% of Rx"
        self.cw_rx_low_pct = qt.QSpinBox()
        self.cw_rx_low_pct.setRange(0, 500)
        self.cw_rx_low_pct.setValue(10)
        self.cw_rx_low_pct.setSuffix(" %")
        self.cw_rx_high_pct = qt.QSpinBox()
        self.cw_rx_high_pct.setRange(1, 1000)
        self.cw_rx_high_pct.setValue(110)
        self.cw_rx_high_pct.setSuffix(" %")
        pctLayout = qt.QHBoxLayout()
        pctLayout.addWidget(qt.QLabel("from"))
        pctLayout.addWidget(self.cw_rx_low_pct)
        pctLayout.addWidget(qt.QLabel("to"))
        pctLayout.addWidget(self.cw_rx_high_pct)
        colorwashFormLayout.addRow("'% of Rx' range: ", pctLayout)

        # Botones de ajuste rápido
        self.cw_auto_button = qt.QPushButton("Auto")
        self.cw_auto_button.setToolTip("2 Gy to 99.5th percentile x 1.1 (original automatic range).")
        self.cw_rx_button = qt.QPushButton("% of Rx")
        self.cw_rx_button.setToolTip("Range set as a percentage of the reference dose (default 10% - 110%).")
        self.cw_brachy_button = qt.QPushButton("Brachy")
        self.cw_brachy_button.setToolTip("20% - 200% of the reference dose, hot spots above 200% hidden.")
        presetsLayout = qt.QHBoxLayout()
        presetsLayout.addWidget(self.cw_auto_button)
        presetsLayout.addWidget(self.cw_rx_button)
        presetsLayout.addWidget(self.cw_brachy_button)
        colorwashFormLayout.addRow("Presets: ", presetsLayout)

        # Leyenda de color en las vistas: visibilidad y tamaño de letra
        self.cw_legend_checkbox = qt.QCheckBox("Show")
        self.cw_legend_checkbox.checked = True
        # Slicer ajusta la letra de la leyenda al tamaño de la barra (ignora el tamaño de fuente),
        # así que el texto se reduce achicando la leyenda: 100% = tamaño estándar de Slicer.
        self.cw_legend_font_spinbox = qt.QSpinBox()
        self.cw_legend_font_spinbox.setRange(20, 150)
        self.cw_legend_font_spinbox.setSingleStep(5)
        self.cw_legend_font_spinbox.setValue(70)
        self.cw_legend_font_spinbox.setSuffix(" %")
        self.cw_legend_font_spinbox.setToolTip(
            "Size of the 'Dose EQD2 (Gy)' legend (bar and text) relative to Slicer's default.")
        legendLayout = qt.QHBoxLayout()
        legendLayout.addWidget(self.cw_legend_checkbox)
        legendLayout.addWidget(qt.QLabel("Size:"))
        legendLayout.addWidget(self.cw_legend_font_spinbox)
        legendLayout.addStretch(1)
        colorwashFormLayout.addRow("Legend: ", legendLayout)

        colorwashGroupBox.enabled = False  # Se habilita cuando existe el EQD2 sumado

        self.cw_range_widget.connect('valuesChanged(double,double)', self.onColorwashChanged)
        self.cw_hide_above_checkbox.connect('toggled(bool)', self.onColorwashChanged)
        self.cw_opacity_slider.connect('valueChanged(double)', self.onColorwashOpacityChanged)
        self.cw_auto_button.connect('clicked(bool)', self.onColorwashPresetAuto)
        self.cw_rx_button.connect('clicked(bool)', self.onColorwashPresetRx)
        self.cw_brachy_button.connect('clicked(bool)', self.onColorwashPresetBrachy)
        self.cw_legend_checkbox.connect('toggled(bool)', self.applyColorwashLegendStyle)
        self.cw_legend_font_spinbox.connect('valueChanged(int)', self.applyColorwashLegendStyle)
        self.colorwashGroupBox = colorwashGroupBox

        # ==========================================================
        # PANEL 4: ANÁLISIS DOSIMÉTRICO (EQD2 METRICS)
        # ==========================================================

        metricsCollapsibleButton = ctk.ctkCollapsibleButton()
        metricsCollapsibleButton.text = "4: EQD2 Metrics, DVH, Export Dicom and PDF Report"
        self.layout.addWidget(metricsCollapsibleButton)
        metricsFormLayout = qt.QFormLayout(metricsCollapsibleButton)

        # Botón para calcular
        self.calc_metrics_button = qt.QPushButton("Calculate Metrics EQD2")
        self.calc_metrics_button.setStyleSheet(
            "background-color: #9b59b6; color: white; font-weight: bold; padding: 5px;")
        metricsFormLayout.addRow(self.calc_metrics_button)

        # ==========================================================
        # SELECTOR DE VOLUMEN PARA DMAX (Dxcc)
        # ==========================================================
        self.dmax_volume_spinbox = qt.QDoubleSpinBox()
        self.dmax_volume_spinbox.setRange(0.0, 10.0)  # Permite evaluar desde absoluto (0.0) hasta 10 cc
        self.dmax_volume_spinbox.setSingleStep(0.01)
        self.dmax_volume_spinbox.setDecimals(2)
        self.dmax_volume_spinbox.setValue(0.03)  # Por defecto: 0.03 cc (Recomendación ICRU)
        self.dmax_volume_spinbox.setToolTip(
            "Volume constraint for Maximum Dose (e.g., 0.03cc for PRV, 2.0cc for hollow organs). Set to 0.0 for Absolute Max.")

        # Agregamos el selector al layout justo antes de la tabla
        metricsFormLayout.addRow("DMax Volume Constraint (cc): ", self.dmax_volume_spinbox)

        # ==========================================================
        # TABLA DE RESULTADOS NATIVA
        # ==========================================================
        self.metrics_table = qt.QTableWidget()
        self.metrics_table.setColumnCount(3)
        # Título inicial por defecto. (Luego onCalculateMetrics lo cambiará dinámicamente)
        self.metrics_table.setHorizontalHeaderLabels(["Structure Name", "DMax 0.03cc (Gy)", "Mean Dose (Gy)"])
        self.metrics_table.horizontalHeader().setSectionResizeMode(
            qt.QHeaderView.Stretch)  # Ajusta las columnas al ancho

        # --- NUEVAS LÍNEAS PARA MEJORAR EL TAMAÑO (UI FIX) ---
        # Establecemos una altura mínima (250 píxeles te mostrará unas 7-8 filas cómodamente)
        self.metrics_table.setMinimumHeight(250)

        # Le decimos a PyQt que la tabla se expanda verticalmente si hay espacio libre
        self.metrics_table.setSizePolicy(qt.QSizePolicy.MinimumExpanding, qt.QSizePolicy.MinimumExpanding)
        # -----------------------------------------------------

        # Agregamos la tabla debajo del selector
        metricsFormLayout.addRow(self.metrics_table)

        # --- SELECTOR DE UNIDADES PARA EL DVH ---
        self.dvh_y_axis_combo = qt.QComboBox()
        self.dvh_y_axis_combo.addItems(["Relative Volume (%)", "Absolute Volume (cc)"])
        self.dvh_y_axis_combo.setStyleSheet("background-color: white; color: black;")
        self.dvh_y_axis_combo.setToolTip("Select the unit for the Y-axis of the DVH.")
        metricsFormLayout.addRow("DVH Volume Unit: ", self.dvh_y_axis_combo)

        # --- EL BOTÓN PARA EL DVH ---
        self.plot_dvh_button = qt.QPushButton("Show DVH")
        self.plot_dvh_button.setStyleSheet("background-color: #e67e22; color: white; font-weight: bold; padding: 5px;")
        metricsFormLayout.addRow(self.plot_dvh_button)

        # --- OPCIONES DE VISUALIZACIÓN DEL DVH ---
        self.dvh_legend_combo = qt.QComboBox()
        self.dvh_legend_combo.addItems(["Right side (outside plot)", "Inside plot (top right)", "Hidden"])
        self.dvh_legend_combo.setStyleSheet("background-color: white; color: black;")
        self.dvh_legend_combo.setToolTip("Where to draw the DVH legend. 'Right side' never covers the curves.")
        metricsFormLayout.addRow("DVH Legend: ", self.dvh_legend_combo)

        self.dvh_clinical_zoom_button = qt.QPushButton("Clinical Zoom")
        self.dvh_clinical_zoom_button.setToolTip(
            "Dose axis up to the clinically relevant dose (ignores small brachytherapy hot spots).")
        self.dvh_full_range_button = qt.QPushButton("Full Dose Range")
        self.dvh_full_range_button.setToolTip(
            "Dose axis up to the D0.1% of the hottest structure (+20%).\n"
            "Near-source brachytherapy voxels (thousands of Gy) are excluded so curves stay readable.")
        dvhZoomLayout = qt.QHBoxLayout()
        dvhZoomLayout.addWidget(self.dvh_clinical_zoom_button)
        dvhZoomLayout.addWidget(self.dvh_full_range_button)
        metricsFormLayout.addRow("DVH View: ", dvhZoomLayout)

        # --- Botón de Exportación DICOM ---
        self.exportButton = qt.QPushButton("Export EQD2 to DICOM ")
        self.exportButton.toolTip = "Exports the calculated EQD2 dose with the original patient's DICOM tags."
        self.exportButton.setStyleSheet("background-color: #28a745; color: white; font-weight: bold; padding: 5px;")
        self.exportButton.enabled = False  # Nace apagado hasta que se calcule la dosis

        # Añadir el botón de exportación al layout
        metricsFormLayout.addRow(self.exportButton)

        # --- Botón de Exportación de Reporte PDF ---
        self.exportPdfButton = qt.QPushButton("Export Clinical Report (PDF)")
        self.exportPdfButton.toolTip = "Generates a detailed PDF report with the analysis configuration and dosimetric results."
        self.exportPdfButton.setStyleSheet("background-color: #c0392b; color: white; font-weight: bold; padding: 5px;")
        # Nace apagado hasta que se calculen las métricas
        self.exportPdfButton.enabled = False

        metricsFormLayout.addRow(self.exportPdfButton)

        # =======================================================
        # CONEXIONES DE SEÑALES
        # =======================================================
        self.calc_metrics_button.connect('clicked(bool)', self.onCalculateMetrics)
        self.plot_dvh_button.connect('clicked(bool)', self.onGenerateDVH)
        self.dvh_legend_combo.connect('currentIndexChanged(int)', self.applyDvhLegendStyle)
        self.dvh_clinical_zoom_button.connect('clicked(bool)', self.onDvhClinicalZoom)
        self.dvh_full_range_button.connect('clicked(bool)', self.onDvhFullRange)
        self.exportButton.connect('clicked(bool)', self.onExportDICOMClicked)
        self.exportPdfButton.connect('clicked(bool)', self.onExportPdfClicked)
        # Conexiones Ninja para intentar auto-rellenar las fracciones en silencio
        if hasattr(self, 'moving_dose_selector'):
            self.moving_dose_selector.connect('currentNodeChanged(vtkMRMLNode*)',
                                              lambda node: self.attemptSilentFractionExtraction(node,
                                                                                                self.fractions_a_spinbox))

        if hasattr(self, 'fixed_dose_selector'):
            self.fixed_dose_selector.connect('currentNodeChanged(vtkMRMLNode*)',
                                             lambda node: self.attemptSilentFractionExtraction(node,
                                                                                               self.fractions_b_spinbox))

        for selector in (self.moving_dose_selector, self.fixed_dose_selector):
            selector.connect('currentNodeChanged(vtkMRMLNode*)', self._updateDoseInputs)
        self._updateDoseInputs()

        # Manual-match: the study dates in the titles (used by the PDF report) follow the selection
        for selector in (self.moving_ct_selector, self.moving_dose_selector,
                         self.fixed_ct_selector, self.fixed_dose_selector):
            selector.connect('currentNodeChanged(vtkMRMLNode*)', self._updateManualTitles)

        # Empuja todo hacia arriba para que quede ordenado
        self.layout.addStretch(1)

        self._updateVisibilityButtons()

        # Guardamos el estado inicial de la interfaz para poder restaurarlo en un análisis nuevo
        self._ui_defaults = self._captureUiDefaults()

        # Si la escena se cierra (botón New Analysis o File > Close Scene) se reinicia la interfaz
        self.addObserver(slicer.mrmlScene, slicer.mrmlScene.EndCloseEvent, self.onSceneEndClose)

    def cleanup(self):
        self._dashed_contours.cleanup()
        self.removeObservers()

    def enter(self):
        self._updateVisibilityButtons()

    # ====================================================================================================================
    # NUEVO ANÁLISIS: LIMPIEZA DE ESCENA, MEMORIA E INTERFAZ
    # ====================================================================================================================
    def _captureUiDefaults(self):
        """Guarda valores y estado (habilitado) de los controles tal como quedan al crear el módulo."""
        defaults = {}

        def own_enabled(widget):
            # Solo el estado propio del control: `enabled` también es False cuando lo que está
            # deshabilitado es el contenedor (p.ej. el grupo del colorwash), y restaurar ese valor
            # dejaría el control bloqueado para siempre.
            return not widget.testAttribute(qt.Qt.WA_ForceDisabled)

        for attr, w in list(self.__dict__.items()):
            try:
                if isinstance(w, (qt.QSpinBox, qt.QDoubleSpinBox)):
                    defaults[attr] = ('value', w.value, own_enabled(w))
                elif isinstance(w, qt.QCheckBox):
                    defaults[attr] = ('checked', w.checked, own_enabled(w))
                elif isinstance(w, ctk.ctkSliderWidget):
                    defaults[attr] = ('value', w.value, own_enabled(w))
                elif isinstance(w, qt.QLineEdit):
                    defaults[attr] = ('text', w.text, own_enabled(w))
                elif isinstance(w, qt.QPushButton):
                    defaults[attr] = ('button', None, own_enabled(w))
            except Exception:
                pass
        return defaults

    def _restoreUiDefaults(self):
        for attr, (kind, value, enabled) in getattr(self, '_ui_defaults', {}).items():
            w = getattr(self, attr, None)
            if w is None:
                continue
            try:
                if kind == 'value':
                    w.value = value
                elif kind == 'checked':
                    w.checked = value
                elif kind == 'text':
                    w.text = value
                w.enabled = enabled
            except Exception as e:
                logging.debug(f"Could not restore {attr}: {e}")

    def resetAnalysisUI(self):
        """Deja todos los paneles como recién abiertos (no toca la escena)."""
        import vtk

        # Estado interno de Python ligado a nodos de la escena anterior
        old_chart = getattr(self, '_dvh_chart_node', None)
        if old_chart is not None:
            self.removeObserver(old_chart, vtk.vtkCommand.ModifiedEvent, self._onDvhChartModified)
        self._dvh_chart_node = None
        self._dvh_series_ids = []
        self.eqd2_node = None
        self._dvh_report = None
        self._metrics_dose = None
        self._eqd2_setup = None
        self._registration_description = None
        self.roi_node = None
        self.quality_combobox.setCurrentIndex(1)
        self.exportPdfButton.enabled = False
        self._hidden_boost_a_node = None
        self._registered_boost_a_node = None
        self._alignment_pending = False
        self.manual_transform_node = None
        self.base_translation = [0.0, 0.0, 0.0]

        # Selectores de nodos
        self._manual_patient_name = None
        self._setSelectorsMode("STRICT")
        for attr, w in list(self.__dict__.items()):
            if isinstance(w, slicer.qMRMLNodeComboBox):
                try:
                    w.setCurrentNode(None)
                except Exception:
                    pass
        if hasattr(self, 'segments_table'):
            try:
                self.segments_table.setSegmentationNode(None)
            except Exception:
                pass

        # Títulos, tablas y controles
        self.rt1_groupBox.setTitle("RT1: Previous Treatment (Moving)")
        self.rt2_groupBox.setTitle("RT2: Current Plan (Fixed)")
        for table in (getattr(self, 'bio_table', None), getattr(self, 'metrics_table', None)):
            if table is not None:
                table.clearContents()
                table.setRowCount(0)
        self._restoreUiDefaults()
        if hasattr(self, 'colorwashGroupBox'):
            self.colorwashGroupBox.enabled = False

        # Vistas: diseño estándar y cortes recentrados
        try:
            slicer.app.layoutManager().setLayout(slicer.vtkMRMLLayoutNode.SlicerLayoutFourUpView)
            slicer.util.resetSliceViews()
        except Exception:
            pass

    def onSceneEndClose(self, caller=None, event=None):
        self._dashed_contours.setNode(None)
        self.resetAnalysisUI()

    def onNewAnalysisClicked(self):
        if not slicer.util.confirmOkCancelDisplay(
                "This will remove ALL data from the scene (CT, doses, structures, registrations, "
                "EQD2 results and DVH) and free the memory.\n\n"
                "Export any report or DICOM you need before continuing.\n\nStart a new analysis?",
                windowTitle="New Analysis"):
            return
        import gc
        slicer.util.showStatusMessage("Clearing scene and freeing memory...")
        slicer.app.processEvents()
        slicer.mrmlScene.Clear(0)  # Dispara EndCloseEvent -> resetAnalysisUI()
        gc.collect()
        slicer.app.processEvents()
        slicer.util.showStatusMessage("Scene cleared. Load the new patient with Fast Load or from the DICOM browser.")

    # ====================================================================================================================
    # FAST LOAD: CT, DOSE AND ONLY THE SELECTED STRUCTURES
    # ====================================================================================================================
    def _offerManualLoad(self, message):
        """Explains why there is nothing to work with and leads the user to the manual method."""
        if slicer.util.confirmYesNoDisplay(
                f"{message}\n\nTo load the data manually, load the files from the DICOM module, come back to "
                "RadReirradiation and click 'Load Data: Manual-match'.\n\nOpen the DICOM module now?",
                windowTitle="Manual Load"):
            slicer.util.selectModule("DICOM")

    def _checkFastLoadRequirements(self):
        if not slicer.dicomDatabase or not slicer.dicomDatabase.isOpen:
            self._offerManualLoad("The DICOM database is not open, so its data cannot be read.")
            return False
        if 'DicomRtImportExportPlugin' not in getattr(slicer.modules, 'dicomPlugins', {}):
            slicer.util.warningDisplay(
                "The SlicerRT extension is required to load RTDOSE and RTSTRUCT files.",
                windowTitle="Fast Load")
            return False
        return True

    def onFastLoadClicked(self, *args):
        if not self._checkFastLoadRequirements():
            return
        try:
            dialog = _FastLoadDialog(self.logic)
            accepted = dialog.exec_()
        except Exception as e:
            logging.exception("Fast Load could not read the DICOM database")
            self._offerManualLoad(f"Fast Load could not read the DICOM database:\n{str(e)}")
            return
        if not accepted:
            return
        selection = dialog.selection

        has_data = (slicer.util.getNodesByClass("vtkMRMLScalarVolumeNode")
                    or slicer.util.getNodesByClass("vtkMRMLSegmentationNode"))
        if has_data and not slicer.util.confirmOkCancelDisplay(
                "The scene already contains data. Fast Load starts a new analysis and will remove ALL data "
                "from the scene.\n\nExport any report or DICOM you need before continuing.\n\nContinue?",
                windowTitle="Fast Load"):
            return
        slicer.mrmlScene.Clear(0)  # Triggers EndCloseEvent -> resetAnalysisUI()

        import time
        start = time.time()
        missing = []
        loaded = {}
        steps = []
        for prefix, label in (("PREV", "RT1"), ("CURR", "RT2")):
            for kind in ("CT", "RS", "DOSE", "BOOST"):
                if selection[prefix].get(kind):
                    steps.append((prefix, label, kind))
        progress = slicer.util.createProgressDialog(maximum=len(steps), windowTitle="Fast Load", autoClose=False)
        progress.setCancelButton(None)
        try:
            for index, (prefix, label, kind) in enumerate(steps):
                progress.labelText = f"Loading {label}: {self._FAST_LOAD_LABELS[kind]}..."
                progress.value = index
                slicer.app.processEvents()
                step_start = time.time()
                item = selection[prefix][kind]
                if kind == "CT":
                    node = self.logic.loadCtSeries(item["files"])
                elif kind == "RS":
                    node, not_loaded = self.logic.loadStructures(item["file"], item["rois"])
                    node.SetAttribute(self.logic.STRUCT_UID_ATTRIBUTE, item["uid"])
                    missing += [f"{label}: {name}" for name in not_loaded]
                else:
                    node = self.logic.loadRtFile(item["file"], "vtkMRMLScalarVolumeNode")
                    if node is None:
                        raise RuntimeError(f"The file {os.path.basename(item['file'])} did not produce a dose volume.")
                loaded[(prefix, kind)] = node
                logging.info(f"Fast Load: {label} {kind} loaded in {time.time() - step_start:.1f} s")
            self._assignFastLoadedNodes(selection, loaded)
        except Exception as e:
            logging.exception("Fast Load failed")
            progress.close()
            # Never leave a half-loaded patient in the scene
            slicer.mrmlScene.Clear(0)
            self._offerManualLoad(f"Fast Load failed and the scene was cleared:\n{str(e)}")
            return
        progress.close()

        elapsed = time.time() - start
        logging.info(f"Fast Load: total time {elapsed:.1f} s")
        slicer.util.showStatusMessage(f"Fast Load completed in {elapsed:.0f} s for {selection['patient']}")
        self._warnMissingStructures(missing)

    _FAST_LOAD_LABELS = {"CT": "CT", "RS": "structures", "DOSE": "dose", "BOOST": "boost dose"}

    def _warnMissingStructures(self, missing):
        if missing:
            slicer.util.warningDisplay(
                "These structures could not be loaded as contours (they are empty or contain a single point):\n\n"
                + "\n".join(missing), windowTitle="Structures Not Loaded")

    def _assignFastLoadedNodes(self, selection, loaded):
        """Tags the loaded nodes with their role and assigns them to the Panel 1 selectors."""
        for (prefix, kind), node in loaded.items():
            volume_type = "DOSE" if kind == "BOOST" else kind
            node.SetAttribute("RadReirradiationRole", f"{prefix}_{volume_type}")
            node.SetAttribute("VolumeType", volume_type)
        self._manual_patient_name = None
        self._setSelectorsMode("STRICT")
        slicer.app.processEvents()

        patient = selection["patient"]
        self.rt1_groupBox.setTitle(
            f"RT1: Previous Treatment (Moving)  [ {patient} | Date: {selection['PREV']['date']} ]")
        self.rt2_groupBox.setTitle(f"RT2: Current Plan (Fixed)  [ {patient} | Date: {selection['CURR']['date']} ]")

        selectors = {
            ("PREV", "CT"): self.moving_ct_selector, ("PREV", "DOSE"): self.moving_dose_selector,
            ("PREV", "RS"): self.moving_rtstruct_selector, ("PREV", "BOOST"): self.moving_boost_dose_selector,
            ("CURR", "CT"): self.fixed_ct_selector, ("CURR", "DOSE"): self.fixed_dose_selector,
            ("CURR", "RS"): self.fixed_rtstruct_selector, ("CURR", "BOOST"): self.fixed_boost_dose_selector,
        }
        self.boost_a_checkbox.setChecked(("PREV", "BOOST") in loaded)
        self.boost_b_checkbox.setChecked(("CURR", "BOOST") in loaded)
        for key, selector in selectors.items():
            selector.setCurrentNode(loaded.get(key))

        self.autoSelectLatestRTStruct()
        slicer.util.setSliceViewerLayers(background=loaded[("CURR", "CT")], foreground=None, fit=True)

    def onAddStructuresClicked(self, *args):
        if not self._checkFastLoadRequirements():
            return
        candidates = []
        for label, selector in (("RT1", self.moving_rtstruct_selector), ("RT2", self.fixed_rtstruct_selector)):
            node = selector.currentNode()
            uid = node.GetAttribute(self.logic.STRUCT_UID_ATTRIBUTE) if node else None
            path = slicer.dicomDatabase.fileForInstance(uid) if uid else None
            if not path or not os.path.exists(path):
                continue
            already = self.logic.loadedRoiNumbers(node)
            rois = [r for r in self.logic.readRoiList(path) if r["number"] not in already]
            if rois:
                candidates.append((label, node, path, rois))
        if not candidates:
            slicer.util.infoDisplay(
                "There are no additional structures to load.\n\n"
                "This option works with patients loaded through Fast Load whose DICOM files are still available.",
                windowTitle="Add Structures")
            return

        dialog = _AddStructuresDialog([(label, rois) for label, _, _, rois in candidates])
        if not dialog.exec_():
            return
        missing = []
        qt.QApplication.setOverrideCursor(qt.Qt.WaitCursor)
        try:
            for (label, node, path, _), numbers in zip(candidates, dialog.selection):
                if numbers:
                    not_loaded = self.logic.addStructures(node, path, numbers)
                    missing += [f"{label}: {name}" for name in not_loaded]
        except Exception as e:
            logging.exception("Add Structures failed")
            qt.QApplication.restoreOverrideCursor()
            slicer.util.errorDisplay(f"Could not add the structures:\n{str(e)}", windowTitle="Add Structures")
            return
        qt.QApplication.restoreOverrideCursor()
        slicer.util.showStatusMessage("Structures added.")
        self._warnMissingStructures(missing)

    def _offerRemoveOtherPatients(self, shNode, keep_patient_id, patients_dict):
        """Con varios pacientes en la escena, ofrece borrar los demás (y sus resultados) de la memoria.
        Devuelve True si se eliminaron."""
        others = [pid for pid in patients_dict if pid != keep_patient_id]
        if not others:
            return False
        other_names = ", ".join(patients_dict[pid] for pid in others)
        if not slicer.util.confirmYesNoDisplay(
                f"Data from other patients is loaded: {other_names}.\n\n"
                "Remove them (and any previous analysis results) from the scene to avoid mixing data "
                "and free memory?",
                windowTitle="Other Patients Loaded"):
            return False

        import gc
        slicer.util.showStatusMessage("Removing other patients from the scene...")
        slicer.app.processEvents()

        # Resultados de análisis previos (EQD2, dosis remuestreadas, transformadas, DVH)
        # que no cuelgan del paciente seleccionado en la jerarquía DICOM
        patient_level = slicer.vtkMRMLSubjectHierarchyConstants.GetDICOMLevelPatient()
        derived_classes = ["vtkMRMLScalarVolumeNode", "vtkMRMLSegmentationNode", "vtkMRMLTransformNode",
                           "vtkMRMLTableNode", "vtkMRMLPlotSeriesNode", "vtkMRMLPlotChartNode"]
        for class_name in derived_classes:
            for node in list(slicer.util.getNodesByClass(class_name)):
                item_id = shNode.GetItemByDataNode(node)
                owner = shNode.GetItemAncestorAtLevel(item_id, patient_level) if item_id else 0
                if owner != keep_patient_id:
                    slicer.mrmlScene.RemoveNode(node)

        # Ramas DICOM completas de los otros pacientes
        for pid in others:
            if shNode.GetItemDataNode(pid) is None and shNode.GetItemName(pid):
                shNode.RemoveItem(pid)

        self.resetAnalysisUI()
        gc.collect()
        slicer.util.showStatusMessage("Other patients removed from the scene.")
        return True

    # ====================================================================================================================
    # FUNCIONES CONECTADAS
    # ==================================================================================================================
    # ==========================================================
    # FUNCIONES AUXILIARES PARA EL MODO MANUAL INTELIGENTE
    # ==========================================================
    def _setSelectorsMode(self, mode):
        """Filters of the Panel 1 selectors:
        STRICT: only the nodes that Fast Load assigned to each role.
        MANUAL: any node of the right type (CT, dose, structures).
        OPEN:   any volume or segmentation, for data without DICOM information."""
        # Limpiar atributos actuales
        selectors = [
            (self.moving_ct_selector, "vtkMRMLScalarVolumeNode"),
            (self.moving_dose_selector, "vtkMRMLScalarVolumeNode"),
            (self.moving_rtstruct_selector, "vtkMRMLSegmentationNode"),
            (self.fixed_ct_selector, "vtkMRMLScalarVolumeNode"),
            (self.fixed_dose_selector, "vtkMRMLScalarVolumeNode"),
            (self.fixed_rtstruct_selector, "vtkMRMLSegmentationNode")
        ]

        for selector, node_type in selectors:
            selector.removeAttribute(node_type, "RadReirradiationRole")
            selector.removeAttribute(node_type, "VolumeType")
        for selector in (self.moving_boost_dose_selector, self.fixed_boost_dose_selector):
            selector.removeAttribute("vtkMRMLScalarVolumeNode", "VolumeType")
            if mode != "OPEN":
                selector.addAttribute("vtkMRMLScalarVolumeNode", "VolumeType", "DOSE")

        if mode == "STRICT":
            self.moving_ct_selector.addAttribute("vtkMRMLScalarVolumeNode", "RadReirradiationRole", "PREV_CT")
            self.moving_dose_selector.addAttribute("vtkMRMLScalarVolumeNode", "RadReirradiationRole", "PREV_DOSE")
            self.moving_rtstruct_selector.addAttribute("vtkMRMLSegmentationNode", "RadReirradiationRole", "PREV_RS")

            self.fixed_ct_selector.addAttribute("vtkMRMLScalarVolumeNode", "RadReirradiationRole", "CURR_CT")
            self.fixed_dose_selector.addAttribute("vtkMRMLScalarVolumeNode", "RadReirradiationRole", "CURR_DOSE")
            self.fixed_rtstruct_selector.addAttribute("vtkMRMLSegmentationNode", "RadReirradiationRole", "CURR_RS")

        elif mode == "MANUAL":
            # El modo manual quita la restricción de PREV/CURR pero MANTIENE la de CT/DOSE
            self.moving_ct_selector.addAttribute("vtkMRMLScalarVolumeNode", "VolumeType", "CT")
            self.moving_dose_selector.addAttribute("vtkMRMLScalarVolumeNode", "VolumeType", "DOSE")
            self.moving_rtstruct_selector.addAttribute("vtkMRMLSegmentationNode", "VolumeType", "RS")

            self.fixed_ct_selector.addAttribute("vtkMRMLScalarVolumeNode", "VolumeType", "CT")
            self.fixed_dose_selector.addAttribute("vtkMRMLScalarVolumeNode", "VolumeType", "DOSE")
            self.fixed_rtstruct_selector.addAttribute("vtkMRMLSegmentationNode", "VolumeType", "RS")

    @staticmethod
    def _isDoseVolume(node):
        if node.GetAttribute("DicomRtImport.DoseVolume") or node.GetAttribute("DICOM.Modality") == "RTDOSE":
            return True
        # The DICOM modality wins over the name: a "Low Dose CT" is not a dose
        shNode = slicer.vtkMRMLSubjectHierarchyNode.GetSubjectHierarchyNode(slicer.mrmlScene)
        item_id = shNode.GetItemByDataNode(node)
        modality = shNode.GetItemAttribute(item_id, "DICOM.Modality") if item_id else ""
        if modality:
            return modality == "RTDOSE"
        return "DOSE" in node.GetName().upper()

    def _updateDoseInputs(self, *args):
        """Marks the volumes that can be used as dose in the calculation: the ones recognized as doses and the ones
        that the user assigned as dose in Panel 1 (e.g. data without DICOM information)."""
        assigned = [self.moving_dose_selector.currentNode(), self.fixed_dose_selector.currentNode()]
        for node in slicer.util.getNodesByClass("vtkMRMLScalarVolumeNode"):
            is_input = node in assigned or self._isDoseVolume(node)
            if is_input and not node.GetAttribute(self.logic.DOSE_INPUT_ATTRIBUTE):
                node.SetAttribute(self.logic.DOSE_INPUT_ATTRIBUTE, "True")
            elif not is_input and node.GetAttribute(self.logic.DOSE_INPUT_ATTRIBUTE):
                node.RemoveAttribute(self.logic.DOSE_INPUT_ATTRIBUTE)

    def _getBoost(self, course):
        """Boost dose and fractions of a course for the calculation, or (None, 0) if its boost box is not checked.
        A checked boost is never left out silently: if something is missing the calculation stops."""
        if course == "RT1":
            checkbox, selector, spinbox, base_selector = (self.boost_a_checkbox, self.moving_boost_dose_selector,
                                                          self.fractions_boost_a_spinbox, self.moving_dose_selector)
        else:
            checkbox, selector, spinbox, base_selector = (self.boost_b_checkbox, self.fixed_boost_dose_selector,
                                                          self.fractions_boost_b_spinbox, self.fixed_dose_selector)
        if not checkbox.isChecked():
            return None, 0
        boost_node = selector.currentNode()
        if boost_node is None:
            raise ValueError(f"The {course} boost is checked but no boost dose is selected in Panel 1.")
        if self._isAssignedAsCt(boost_node):
            raise ValueError(f"A CT is selected as the {course} boost dose. Check Panel 1.")
        if boost_node == base_selector.currentNode():
            raise ValueError(f"The {course} base dose and boost dose are the same volume. Check Panel 1.")
        if spinbox.value <= 0:
            raise ValueError(f"The {course} boost has 0 fractions. Enter the boost fractions in Panel 1, "
                             "or uncheck the boost if it must not be added.")
        # RT1 is moved by the registration, so its boost must have been moved with it
        if course == "RT1" and self.dose_a_selector.currentNode() != self.moving_dose_selector.currentNode():
            if self._hidden_boost_a_node is None or self._registered_boost_a_node != boost_node:
                raise ValueError("The RT1 boost was added or changed after the registration. "
                                 "Run the registration again to align it.")
            boost_node = self._hidden_boost_a_node
        return boost_node, spinbox.value

    def _isAssignedAsCt(self, node):
        return node is not None and node in (self.moving_ct_selector.currentNode(), self.fixed_ct_selector.currentNode())

    def onManualLoadClicked(self, *args):
        """Backup loading method: the user assigns by hand any data that is already in the scene."""
        nodes = (list(slicer.util.getNodesByClass("vtkMRMLScalarVolumeNode"))
                 + list(slicer.util.getNodesByClass("vtkMRMLSegmentationNode")))
        if not nodes:
            self._offerManualLoad("There is no data in the scene.")
            return

        # DICOM patient of each node (0: no DICOM information)
        shNode = slicer.vtkMRMLSubjectHierarchyNode.GetSubjectHierarchyNode(slicer.mrmlScene)
        patient_level = slicer.vtkMRMLSubjectHierarchyConstants.GetDICOMLevelPatient()
        owners = {}
        patients = {}
        for node in nodes:
            item_id = shNode.GetItemByDataNode(node)
            patient_id = shNode.GetItemAncestorAtLevel(item_id, patient_level) if item_id else 0
            owners[node.GetID()] = patient_id
            if patient_id:
                patients[patient_id] = shNode.GetItemName(patient_id)

        selected = set(patients)
        if len(patients) > 1:
            ids = list(patients)
            # Numbered, because the same person can appear twice with the same name and different IDs
            options = [f"{i}. {patients[pid]}" for i, pid in enumerate(ids, 1)]
            options.append("All of them (same person with different patient IDs)")
            choice = qt.QInputDialog.getItem(None, "Manual-match", "Select the patient to assign manually:",
                                             options, 0, False)
            if not choice:
                return
            index = options.index(choice)
            if index < len(ids):
                selected = {ids[index]}
                if self._offerRemoveOtherPatients(shNode, ids[index], patients):
                    nodes = (list(slicer.util.getNodesByClass("vtkMRMLScalarVolumeNode"))
                             + list(slicer.util.getNodesByClass("vtkMRMLSegmentationNode")))

        self._manual_patient_name = None  # No title updates while the selectors change
        for node in nodes:
            node.RemoveAttribute("RadReirradiationRole")
            node.RemoveAttribute("VolumeType")
            owner = owners[node.GetID()]
            # Data without a patient (e.g. an external Monte Carlo dose) is offered too, except our own results
            is_result = (node == getattr(self, "eqd2_node", None)
                         or any(tag in node.GetName().upper() for tag in ("_RESAMPLED", "EQD2")))
            if owner in selected or (not owner and not is_result):
                if node.IsA("vtkMRMLSegmentationNode"):
                    volume_type = "RS"
                else:
                    volume_type = "DOSE" if self._isDoseVolume(node) else "CT"
                node.SetAttribute("VolumeType", volume_type)
        # Without DICOM information the volume type is only a guess, so nothing is filtered out
        self._setSelectorsMode("MANUAL" if patients else "OPEN")

        # The user assigns everything from scratch
        for selector in (self.moving_ct_selector, self.moving_dose_selector, self.moving_rtstruct_selector,
                         self.fixed_ct_selector, self.fixed_dose_selector, self.fixed_rtstruct_selector):
            selector.setCurrentNode(None)

        self._manual_patient_name = " / ".join(patients[pid] for pid in patients if pid in selected) or "No DICOM patient"
        self._updateManualTitles()
        self.autoSelectLatestRTStruct()
        slicer.util.showStatusMessage(f"Manual mode unlocked for: {self._manual_patient_name}. Please assign files.")

    def _getStudyDate(self, *nodes):
        """Study date (YYYYMMDD) of the first node that has one, or ''."""
        shNode = slicer.vtkMRMLSubjectHierarchyNode.GetSubjectHierarchyNode(slicer.mrmlScene)
        study_level = slicer.vtkMRMLSubjectHierarchyConstants.GetDICOMLevelStudy()
        for node in nodes:
            item_id = shNode.GetItemByDataNode(node) if node else 0
            study_id = shNode.GetItemAncestorAtLevel(item_id, study_level) if item_id else 0
            date = shNode.GetItemAttribute(study_id, 'DICOM.StudyDate') if study_id else ""
            if date:
                return date
        return ""

    def _updateManualTitles(self, *args):
        """Shows patient and study dates of the manual selection. The PDF report reads the dates from these titles."""
        if self._manual_patient_name is None:
            return
        prev = self._getStudyDate(self.moving_dose_selector.currentNode(), self.moving_ct_selector.currentNode())
        curr = self._getStudyDate(self.fixed_dose_selector.currentNode(), self.fixed_ct_selector.currentNode())
        name = self._manual_patient_name
        warning = " | CHECK: later than RT2" if prev and curr and prev > curr else ""
        self.rt1_groupBox.setTitle(
            f"RT1: Previous Treatment (Moving)  [ {name} | Date: {_formatDicomDate(prev)}{warning} | MANUAL ]")
        self.rt2_groupBox.setTitle(
            f"RT2: Current Plan (Fixed)  [ {name} | Date: {_formatDicomDate(curr)} | MANUAL ]")

    def onCenterButtonClicked(self):

        # A normal DICOM load brings every structure of the RTSTRUCT, so they are hidden for a clean start.
        # With Fast Load the user already chose the structures, so their visibility is kept.
        self._setStructuresVisible(
            [n for n in slicer.util.getNodesByClass("vtkMRMLSegmentationNode") if not self._isFastLoaded(n)], False)
        # SEGURIDAD: Limpiar interfaz ANTES de hacer cualquier cálculo
        self.resetResultsDisplay()

        fixed_ct = self.fixed_ct_selector.currentNode()
        moving_ct = self.moving_ct_selector.currentNode()

        # 1. Validación de seguridad básica
        if not fixed_ct or not moving_ct:
            slicer.util.warningDisplay("Please select the Fixed CT and Moving CT first.")
            return

        # 2. Validación: Evitar la ilusión óptica de Slicer
        if fixed_ct == moving_ct:
            slicer.util.warningDisplay("Fixed CT and Moving CT cannot be the exact same volume.")
            return

        import numpy as np
        import vtk

        try:
            # ==========================================================
            # NUEVO: VALIDACIÓN ANTI "CLOSE SCENE" (Exorcismo de Fantasmas)
            # ==========================================================
            if self.manual_transform_node:
                try:
                    # Intentamos buscar el nodo en la escena actual
                    if not slicer.mrmlScene.GetNodeByID(self.manual_transform_node.GetID()):
                        self.manual_transform_node = None  # Estaba borrado, reseteamos la variable
                except:
                    # Si el C++ fue destruido, pedir el GetID falla. Lo atrapamos aquí.
                    self.manual_transform_node = None

            # Si la variable está vacía (o la acabamos de vaciar), creamos un volante nuevo y real
            if not self.manual_transform_node:
                self.manual_transform_node = slicer.mrmlScene.AddNewNodeByClass("vtkMRMLTransformNode",
                                                                                "Manual_PreAlign")
            # ==========================================================

            moving_ct.SetAndObserveTransformNodeID(None)
            slicer.app.processEvents()

            # Cálculo de centros
            def get_true_center(volume_node):
                matrix = vtk.vtkMatrix4x4()
                volume_node.GetIJKToRASMatrix(matrix)
                image_data = volume_node.GetImageData()
                if image_data:
                    dims = image_data.GetDimensions()
                    center_ijk = [dims[0] / 2.0, dims[1] / 2.0, dims[2] / 2.0, 1.0]
                    center_ras = matrix.MultiplyPoint(center_ijk)
                    return np.array(center_ras[0:3])
                else:
                    bounds = np.zeros(6)
                    volume_node.GetBounds(bounds)
                    return np.array(
                        [(bounds[0] + bounds[1]) / 2.0, (bounds[2] + bounds[3]) / 2.0, (bounds[4] + bounds[5]) / 2.0])

            cf = get_true_center(fixed_ct)
            cm = get_true_center(moving_ct)

            self.base_translation = cf - cm

            # Resetear barras visualmente (sin disparar el evento)
            for slider in (self.sliderX, self.sliderY, self.sliderZ,
                           self.sliderPitch, self.sliderRoll, self.sliderYaw):
                slider.blockSignals(True)
                slider.value = 0
                slider.blockSignals(False)

            self.updateManualTransform(0, 0, 0)
            moving_ct.SetAndObserveTransformNodeID(self.manual_transform_node.GetID())
            self._attachPreviousStructuresToManualAlignment()
            self._alignment_pending = True
            self._setRoiVisible(self.roi_checkbox.isChecked())  # Hidden by the previous registration

            slicer.util.setSliceViewerLayers(background=fixed_ct, foreground=moving_ct, foregroundOpacity=0.5)
            slicer.modules.markups.logic().JumpSlicesToLocation(cf[0], cf[1], cf[2], True)

            # Despertar las barras
            self.sliderX.enabled = True
            self.sliderY.enabled = True
            self.sliderZ.enabled = True

            self.sliderPitch.enabled = True
            self.sliderRoll.enabled = True
            self.sliderYaw.enabled = True

            slicer.util.showStatusMessage("CTs Centered .")

        except Exception as e:
            slicer.util.errorDisplay(f"Error during Auto-Center: {str(e)}\nPlease check if the CT is fully loaded.")

    def onSliderValueChanged(self, value):
        # Bloque de seguridad para cuando mueves las barras
        if self.manual_transform_node:
            try:
                # Comprobar que el nodo existe en la escena antes de inyectarle movimiento
                if slicer.mrmlScene.GetNodeByID(self.manual_transform_node.GetID()):
                    self.updateManualTransform(
                        self.sliderX.value, self.sliderY.value, self.sliderZ.value,
                        self.sliderPitch.value, self.sliderRoll.value, self.sliderYaw.value)
                    moving_ct = self.moving_ct_selector.currentNode()
                    if moving_ct and moving_ct.GetTransformNodeID() == self.manual_transform_node.GetID():
                        self._alignment_pending = True
            except:
                pass  # Ignorar silenciosamente si el nodo es un fantasma

    def updateManualTransform(self, dx, dy, dz, pitch=0, roll=0, yaw=0):
        import vtk
        # 1. IDENTIFICAR EL VOLUMEN MÓVIL
        # Asegúrate de que este sea el nombre correcto de tu selector del CT previo
        moving_volume = self.moving_ct_selector.currentNode()

        if not moving_volume:
            return

        # ---  Memorizar el centro para evitar el "brinco" visual ---
        volume_id = moving_volume.GetID()
        current_origin = moving_volume.GetOrigin()

        # Si es la primera vez que movemos ESTE volumen, le calculamos el centro puro
        if not hasattr(self, "pure_center_id") or self.pure_center_id != volume_id or \
                not hasattr(self, "pure_center_origin") or self.pure_center_origin != current_origin:

            moving_volume.SetAndObserveTransformNodeID(None)
            bounds = [0, 0, 0, 0, 0, 0]
            moving_volume.GetRASBounds(bounds)
            cx = (bounds[0] + bounds[1]) / 2.0
            cy = (bounds[2] + bounds[3]) / 2.0
            cz = (bounds[4] + bounds[5]) / 2.0

            # Guardamos los datos en la memoria del módulo
            self.pure_center = (cx, cy, cz)
            self.pure_center_id = volume_id
            self.pure_center_origin = current_origin  # Memorizamos el origen actual

            moving_volume.SetAndObserveTransformNodeID(self.manual_transform_node.GetID())
        else:
            # Si ya lo habíamos medido, simplemente rescatamos el dato de la memoria
            cx, cy, cz = self.pure_center

        # ------------------------------------------------------------------------

        # CREAR LA MATRIZ DE TRANSFORMACIÓN
        transform = vtk.vtkTransform()
        transform.PostMultiply()

        # PASO A: Llevar al origen
        transform.Translate(-cx, -cy, -cz)

        # PASO B: Rotar
        transform.RotateX(pitch)
        transform.RotateY(roll)
        transform.RotateZ(yaw)

        # PASO C: Devolver al centro
        transform.Translate(cx, cy, cz)

        # PASO D: Traslación final de los sliders
        transform.Translate(self.base_translation[0] + dx,
                            self.base_translation[1] + dy,
                            self.base_translation[2] + dz)

        self.manual_transform_node.SetMatrixTransformToParent(transform.GetMatrix())


    def onAdvancedRotationToggled(self, isChecked):
        """Muestra u oculta los sliders de rotación para mantener la interfaz limpia."""
        if isChecked:
            self.sliderPitch.show()
            self.sliderRoll.show()
            self.sliderYaw.show()
        else:
            self.sliderPitch.hide()
            self.sliderRoll.hide()
            self.sliderYaw.hide()
            # Opcional: Si se ocultan, podríamos devolver la rotación a 0 para mayor seguridad clínica.
            # Por ahora solo los ocultamos para no perder el trabajo del usuario.

    def onManualOnlyToggled(self, isChecked):
        """Si el usuario decide usar SOLO alineación manual, desactivamos las opciones del registro automático."""
        if isChecked:
            self.affine_checkbox.setChecked(False)
            self.deformable_checkbox.setChecked(False)
            self.affine_checkbox.setEnabled(False)
            self.deformable_checkbox.setEnabled(False)
            self.roi_checkbox.setChecked(False)
            self.roi_checkbox.setEnabled(False)
            self.quality_combobox.setEnabled(False)
            self.advanced_rotation_checkbox.setEnabled(True)  # Permitir rotación manual
            self.registerButton.text = "Apply Manual Alignment & Resample Dose"
            self.registerButton.setStyleSheet("background-color: #d35400; color: white; font-weight: bold;")  # Naranja
        else:
            self.affine_checkbox.setEnabled(True)
            self.deformable_checkbox.setEnabled(True)
            self.roi_checkbox.setEnabled(True)
            self.quality_combobox.setEnabled(True)
            self.registerButton.text = "Auto-Registration and Dose Resample"
            self.registerButton.setStyleSheet(
                "background-color: #2196F3; color: white; font-weight: bold;")  # Azul original
            # --- PROTECCIÓN ANTI-BRAINSFIT ---
            # Deshabilitamos la rotación
            self.advanced_rotation_checkbox.setChecked(False)
            self.advanced_rotation_checkbox.setEnabled(False)
            self.onAdvancedRotationToggled(False)  # Esto oculta los sliders

            # Reseteamos los valores de rotación a 0 para asegurar un inicio limpio
            self.sliderPitch.value = 0
            self.sliderRoll.value = 0
            self.sliderYaw.value = 0

    # ====================================================================================================
    #              REGION OF INTEREST (ROI) OF THE AUTOMATIC REGISTRATION
    # ====================================================================================================
    def _roiNode(self):
        """ROI box, or None if it does not exist or was deleted from the scene."""
        if self.roi_node and not slicer.mrmlScene.IsNodePresent(self.roi_node):
            self.roi_node = None
        return self.roi_node

    def _setRoiBounds(self, bounds):
        node = self._roiNode()
        if not node:
            node = slicer.mrmlScene.AddNewNodeByClass("vtkMRMLMarkupsROINode", "Registration_ROI")
            node.CreateDefaultDisplayNodes()
            display_node = node.GetDisplayNode()
            display_node.SetFillVisibility(False)
            display_node.SetHandlesInteractive(True)
            # The registration uses a box aligned with the patient axes
            display_node.SetRotationHandleVisibility(False)
            display_node.SetPointLabelsVisibility(False)
            display_node.SetPropertiesLabelVisibility(False)
            self.roi_node = node
        node.SetXYZ([(bounds[2 * i] + bounds[2 * i + 1]) / 2.0 for i in range(3)])
        node.SetRadiusXYZ([(bounds[2 * i + 1] - bounds[2 * i]) / 2.0 for i in range(3)])

    def onRoiToggled(self, isChecked):
        self.roi_widget.setVisible(isChecked)
        if isChecked and not self._roiNode():
            fixed_ct = self.fixed_ct_selector.currentNode()
            if not fixed_ct:
                slicer.util.warningDisplay("Select the current CT in Panel 1 before using the region of interest.",
                                           windowTitle="Region of Interest")
                self.roi_checkbox.setChecked(False)
                return
            try:
                self._setRoiBounds(self.logic.defaultRoiBounds(fixed_ct))
            except Exception as e:
                slicer.util.errorDisplay(f"The box could not be created:\n{e}", windowTitle="Region of Interest")
                self.roi_checkbox.setChecked(False)
                return
        self._setRoiVisible(isChecked)

    def _setRoiVisible(self, visible):
        if self._roiNode():
            self.roi_node.GetDisplayNode().SetVisibility(visible)

    @staticmethod
    def _targetsFirst(name):
        """Sorting key: PTVs, other target volumes and then the rest, in alphabetical order."""
        upper = name.upper()
        group = 0 if "PTV" in upper else 1 if any(t in upper for t in ("CTV", "GTV", "ITV")) else 2
        return group, upper

    def _segmentsForRoi(self, node):
        """Structures of the node as (node, segment id, name), the most probable targets first."""
        if not node:
            return []
        segmentation = node.GetSegmentation()
        ids = [segmentation.GetNthSegmentID(i) for i in range(segmentation.GetNumberOfSegments())]
        segments = [(node, segment_id, segmentation.GetSegment(segment_id).GetName()) for segment_id in ids]
        return sorted(segments, key=lambda segment: self._targetsFirst(segment[2]))

    def _updateRoiFitMenu(self):
        current = self._segmentsForRoi(self.fixed_rtstruct_selector.currentNode())
        previous = self._segmentsForRoi(self._previousStructures())

        def add(menu, text, segments):
            action = menu.addAction(text.replace("&", "&&"))
            action.connect('triggered(bool)', lambda checked=False: self.onFitRoiToSegments(segments))

        def addAll(menu, text, segments):
            # Body, couch and similar structures would make the box as large as the CT
            segments = [s for s in segments if not self.logic.isBulkyStructure(re.sub("_PREV$", "", s[2]))]
            if segments:
                add(menu, text, segments)

        self.roi_fit_menu.clear()
        self.roi_fit_rt1_menu.clear()
        for menu, segments, label in ((self.roi_fit_menu, current, "RT2"), (self.roi_fit_rt1_menu, previous, "RT1")):
            for segment in segments:
                add(menu, segment[2], [segment])
            if segments:
                menu.addSeparator()
                addAll(menu, f"All {label} Structures", segments)
        if previous:
            if current:
                addAll(self.roi_fit_menu, "All Structures (RT1 + RT2)", current + previous)
            self.roi_fit_menu.addMenu(self.roi_fit_rt1_menu)
        if not current and not previous:
            self.roi_fit_menu.addAction("No structures loaded").setEnabled(False)

    @staticmethod
    def _segmentBounds(node, segment_id):
        """Bounds of one structure without the transform of the node, or None if it is empty.

        vtkSegment.GetBounds is not valid here: a labelmap can be shared by several structures, and then it
        returns the bounds of all of them."""
        segment = node.GetSegmentation().GetSegment(segment_id)
        if not segment:
            return None
        converter = slicer.vtkSegmentationConverter
        for name in (converter.GetSegmentationPlanarContourRepresentationName(),
                     converter.GetSegmentationClosedSurfaceRepresentationName()):
            contours = segment.GetRepresentation(name)
            if contours and contours.GetNumberOfPoints() > 0:
                return contours.GetBounds()
        # Structures without contours, e.g. painted in the Segment Editor
        labelmap = slicer.vtkOrientedImageData()
        extent = [0, -1, 0, -1, 0, -1]
        if (not node.GetBinaryLabelmapRepresentation(segment_id, labelmap)
                or not slicer.vtkOrientedImageDataResample.CalculateEffectiveExtent(labelmap, extent)):
            return None
        labelmap.SetExtent(extent)
        bounds = [0.0] * 6
        labelmap.GetBounds(bounds)
        return bounds

    def onFitRoiToSegments(self, segments):
        """Places the box around the structures, in their current position, plus the margin."""
        box = vtk.vtkBoundingBox()
        for node, segment_id, _ in segments:
            bounds = self._segmentBounds(node, segment_id)
            if not bounds:
                continue
            # RT1 structures are moved by the alignment
            to_world = vtk.vtkGeneralTransform()
            slicer.vtkMRMLTransformNode.GetTransformBetweenNodes(node.GetParentTransformNode(), None, to_world)
            for x in bounds[0:2]:
                for y in bounds[2:4]:
                    for z in bounds[4:6]:
                        box.AddPoint(to_world.TransformPoint(x, y, z))
        if not box.IsValid():
            slicer.util.warningDisplay("The selected structure has no contours.", windowTitle="Region of Interest")
            return
        box.Inflate(self.roi_margin_spinbox.value)
        bounds = [0.0] * 6
        box.GetBounds(bounds)
        self._setRoiBounds(bounds)
        self._setRoiVisible(True)
        slicer.modules.markups.logic().JumpSlicesToLocation(*[(bounds[2 * i] + bounds[2 * i + 1]) / 2.0
                                                              for i in range(3)], True)

    # ====================================================================================================
    #              BOTON CALCULO EQD2
    # =========================================================================================================
    def onApplyButton(self):
        # SEGURIDAD: Limpiar interfaz ANTES de hacer cualquier cálculo
        self.resetResultsDisplay()
        # Bloqueamos el botón temporalmente para que no hagan doble clic
        self.applyButton.setEnabled(False)

        # ==========================================================
        # 1. CREAR VENTANA DE ESPERA (PROGRESS DIALOG)
        # ==========================================================
        progress_dialog = slicer.util.createProgressDialog(
            parent=slicer.util.mainWindow(),
            labelText="Calculating 3D Voxel-Based Dose EQD2...\n\nThis may take a moment. Please wait.",
            maximum=0  # La barra se mueve de lado a lado infinitamente
        )
        progress_dialog.windowTitle = "RadReirradiation - Processing Dose"
        progress_dialog.setCancelButton(None)
        progress_dialog.show()
        slicer.app.processEvents()

        try:
            slicer.util.showStatusMessage("Validating biological parameters... Please wait.")

            # ==========================================================
            # 2. RECOLECCIÓN DE TABLA BIOLÓGICA (Panel 3.1)
            # ==========================================================
            current_bio_setup = self.getBiologicalConfiguration()

            if not current_bio_setup:
                slicer.util.warningDisplay(
                    "The biological table is empty. Please load and configure the structures first.",
                    windowTitle="Validation Error")
                return

            # Imprimimos en la consola de Slicer para trazabilidad clínica (QA)
            print("\n--- RadReirradiation: Biological Configuration ---")
            for structure, config in current_bio_setup.items():
                print(
                    f"[{structure}] -> Role: {config['role']} | α/β: {config['alpha_beta']} | Rec: {config['recovery_percent']}% | Wins: {config['priority']}")
            print("------------------------------------------------\n")

            # ==========================================================
            # 3. RECOLECCIÓN DE VARIABLES (Base y Boost)
            # ==========================================================
            if self._alignment_pending:
                raise ValueError("The RT1 alignment was changed after the last registration. "
                                 "Run the registration in Panel 2 again before calculating the EQD2.")
            dose_a_node = self.dose_a_selector.currentNode()
            dose_b_node = self.dose_b_selector.currentNode()
            if self._isAssignedAsCt(dose_a_node) or self._isAssignedAsCt(dose_b_node):
                raise ValueError("A CT is selected as dose. Check the doses in Panel 2.")
            fx_a = self.fractions_a_spinbox.value
            fx_b = self.fractions_b_spinbox.value

            boost_a_node, fx_boost_a = self._getBoost("RT1")
            boost_b_node, fx_boost_b = self._getBoost("RT2")

            custom_name = ""
            if hasattr(self, 'output_name_input'):
                custom_name = self.output_name_input.text.strip()

            # ==========================================================
            # 4. LLAMADA AL MOTOR MATEMÁTICO
            # ==========================================================
            slicer.util.showStatusMessage("Calculating spatial EQD2 with NumPy and SimpleITK...")

            # Llamamos a la función actualizada con los parámetros del boost
            resultado = self.logic.procesarDosis(
                dose_a_node=dose_a_node,
                dose_b_node=dose_b_node,
                fx_a=fx_a,
                fx_b=fx_b,
                bio_config=current_bio_setup,
                custom_name=custom_name,
                boost_a_node=boost_a_node,
                fx_boost_a=fx_boost_a,
                boost_b_node=boost_b_node,
                fx_boost_b=fx_boost_b
            )

            # ==========================================================
            # 5. ACTUALIZACIÓN VISUAL POST-CÁLCULO
            # ==========================================================
            self.eqd2_node = resultado
            # The PDF report documents these settings, even if the controls are edited afterwards
            self._eqd2_setup = {
                "eqd2_id": resultado.GetID(),
                "bio_config": current_bio_setup,
                "registration": self._registration_description,
                "dose_a": dose_a_node.GetName(), "dose_b": dose_b_node.GetName(),
                "fx_a": fx_a, "fx_b": fx_b,
                "boost_a": boost_a_node.GetName() if boost_a_node else None, "fx_boost_a": fx_boost_a,
                "boost_b": boost_b_node.GetName() if boost_b_node else None, "fx_boost_b": fx_boost_b,
            }
            self.initColorwashControls()

            if hasattr(self, 'exportButton'):
                self.exportButton.enabled = True

            slicer.util.showStatusMessage("Voxel-Based EQD2 calculation completed!")
            slicer.util.infoDisplay("Cumulative EQD2 calculation successfully completed!",
                                    windowTitle="RadReirradiation Success")

        except Exception as e:
            slicer.util.errorDisplay(f"Calculation Error:\n{str(e)}", windowTitle="RadReirradiation Error")
            import traceback
            traceback.print_exc()

        finally:
            # Al terminar (o si hay error), volvemos a habilitar el botón y cerrar la ventana
            self.applyButton.setEnabled(True)
            slicer.util.showStatusMessage("Ready.")
            progress_dialog.close()

    # ==========================================================
    # CONTROL INTERACTIVO DEL COLORWASH (EQD2 SUMADO)
    # ==========================================================
    def _hasEqd2Node(self):
        node = getattr(self, 'eqd2_node', None)
        return node is not None and slicer.mrmlScene.IsNodePresent(node)

    def initColorwashControls(self):
        """Configura los sliders con el rango del EQD2 recién calculado y aplica el rango automático."""
        if not self._hasEqd2Node():
            return
        import numpy as np
        dosis_max = float(np.max(slicer.util.arrayFromVolume(self.eqd2_node)))
        slider_max = max(1.0, np.ceil(dosis_max * 1.05))

        self.cw_range_widget.blockSignals(True)
        self.cw_range_widget.maximum = slider_max
        self.cw_range_widget.blockSignals(False)

        self.colorwashGroupBox.enabled = True
        self.onColorwashPresetAuto()
        self.onColorwashOpacityChanged(self.cw_opacity_slider.value)
        self.applyColorwashLegendStyle()

    def applyColorwashLegendStyle(self, *args):
        """Visibilidad y tamaño de letra de la leyenda 'Dose EQD2 (Gy)' en las vistas."""
        if not self._hasEqd2Node():
            return
        try:
            legend = slicer.modules.colors.logic().GetColorLegendDisplayNode(self.eqd2_node)
        except Exception:
            legend = None
        if legend is None:
            return
        # vtkSlicerScalarBarActor calcula el tamaño de letra para que quepa en la barra
        # (y el título copia ese tamaño), por eso se escala el tamaño de la leyenda.
        # Tamaño estándar de Slicer: 15% del ancho y 50% del alto de la vista.
        factor = self.cw_legend_font_spinbox.value / 100.0
        wasModified = legend.StartModify()
        legend.SetVisibility(self.cw_legend_checkbox.checked)
        legend.SetSize(0.15 * factor, 0.5 * factor)
        legend.EndModify(wasModified)

    def _setColorwashRange(self, minimo, maximo, hide_above=None):
        maximo = min(maximo, self.cw_range_widget.maximum)
        minimo = max(0.0, min(minimo, maximo - 0.1))
        self.cw_range_widget.blockSignals(True)
        self.cw_hide_above_checkbox.blockSignals(True)
        self.cw_range_widget.setValues(minimo, maximo)
        if hide_above is not None:
            self.cw_hide_above_checkbox.checked = hide_above
        self.cw_range_widget.blockSignals(False)
        self.cw_hide_above_checkbox.blockSignals(False)
        self.onColorwashChanged()

    def onColorwashChanged(self, *args):
        if not self._hasEqd2Node():
            return
        self.logic.aplicarColorwash(
            self.eqd2_node,
            self.cw_range_widget.minimumValue,
            self.cw_range_widget.maximumValue,
            hide_above=self.cw_hide_above_checkbox.checked)

    def onColorwashOpacityChanged(self, value):
        slicer.util.setSliceViewerLayers(foregroundOpacity=value)

    def onColorwashPresetAuto(self, *args):
        if not self._hasEqd2Node():
            return
        minimo, maximo = self.logic.calcularRangoColorwashAuto(self.eqd2_node)
        self._setColorwashRange(minimo, maximo, hide_above=False)

    def _getReferenceDose(self):
        rx = self.cw_reference_spinbox.value
        if rx <= 0:
            slicer.util.warningDisplay(
                "Enter the reference (prescription) dose in EQD2 Gy before using this preset.",
                windowTitle="Dose Colorwash")
            return None
        return rx

    def onColorwashPresetRx(self, *args):
        if not self._hasEqd2Node():
            return
        rx = self._getReferenceDose()
        if rx is None:
            return
        low = rx * self.cw_rx_low_pct.value / 100.0
        high = rx * self.cw_rx_high_pct.value / 100.0
        self._setColorwashRange(low, high, hide_above=False)

    def onColorwashPresetBrachy(self, *args):
        if not self._hasEqd2Node():
            return
        rx = self._getReferenceDose()
        if rx is None:
            return
        self._setColorwashRange(rx * 0.20, rx * 2.0, hide_above=True)

    def updateVisualizationSelector(self, node=None):
        """Filtra el combobox del Panel 2 para mostrar solo las estructuras cargadas en el Panel 1"""
        segmentation_nodes = list(slicer.util.getNodesByClass("vtkMRMLSegmentationNode"))

        # 1. Quitamos la etiqueta especial a TODAS las estructuras de la escena
        for seg_node in segmentation_nodes:
            seg_node.RemoveAttribute("RadReirradiationUse")

        # 2. Leemos qué seleccionó el usuario exactamente en el Panel 1
        fixed_node = getattr(self, 'fixed_rtstruct_selector', None)
        moving_node = getattr(self, 'moving_rtstruct_selector', None)

        # 3. Le ponemos la etiqueta VIP SOLO a las elegidas
        if fixed_node and fixed_node.currentNode():
            fixed_node.currentNode().SetAttribute("RadReirradiationUse", "True")

        if moving_node and moving_node.currentNode():
            moving_node.currentNode().SetAttribute("RadReirradiationUse", "True")

        self._updatePreviousContours()
        self._updateVisibilityButtons()

    def onRegisterButton(self):

        fixed_ct = self.fixed_ct_selector.currentNode()
        moving_ct = self.moving_ct_selector.currentNode()
        moving_dose = self.moving_dose_selector.currentNode()
        fixed_dose = self.fixed_dose_selector.currentNode()
        moving_rtstruct = self.moving_rtstruct_selector.currentNode()
        fixed_rtstruct = self.fixed_rtstruct_selector.currentNode()

        # =======================================================
        # 0. NUEVO: LECTURA DEL BOOST SECUENCIAL (Si está activo)
        # =======================================================
        boost_rt1_node = None
        if hasattr(self, 'moving_boost_dose_selector') and hasattr(self, 'boost_a_checkbox'):
            if self.boost_a_checkbox.isChecked():
                boost_rt1_node = self.moving_boost_dose_selector.currentNode()

        # =======================================================
        # 1. CACHÉ DE ESTADO DE UI (Protección contra el refresco)
        # =======================================================
        estructura_visualizacion_activa = self.rtstruct_selector.currentNode()

        # Leemos qué algoritmos quiere el usuario
        use_deformable = self.deformable_checkbox.isChecked()
        use_affine = self.affine_checkbox.isChecked()
        use_manual_only = self.manual_only_checkbox.isChecked()  # <-- Leemos la nueva casilla

        if not fixed_ct or not moving_ct or not moving_dose:
            slicer.util.errorDisplay("Please select the two CTs and the Dose you wish to align.",
                                     windowTitle="Data is missing")
            return

        if any(self._isAssignedAsCt(dose) for dose in (moving_dose, fixed_dose, boost_rt1_node)):
            slicer.util.errorDisplay("The same volume is assigned as CT and as dose. Check the selection in Panel 1.",
                                     windowTitle="Check the Doses")
            return

        # The dose is only moved by the manual transform if the CT is on it. Otherwise (e.g. after an automatic
        # registration) it would be resampled without any alignment.
        manual_id = self.manual_transform_node.GetID() if self.manual_transform_node else None
        if use_manual_only and moving_ct.GetTransformNodeID() != manual_id:
            slicer.util.errorDisplay("The Previous CT is not in manual alignment, so its dose would not be aligned.\n\n"
                                     "Click Auto-Center CTs, adjust the position and apply the manual alignment again.",
                                     windowTitle="Manual Alignment Required")
            return

        roi_bounds = None
        if self.roi_checkbox.isChecked() and not use_manual_only:
            if not self._roiNode():
                slicer.util.errorDisplay("The box of the region of interest was deleted.\n\n"
                                         "Uncheck and check the ROI option to create it again.",
                                         windowTitle="Region of Interest")
                return
            roi_bounds = [0.0] * 6
            self.roi_node.GetRASBounds(roi_bounds)

        # Moving the sliders means that the user chose the starting position
        manually_adjusted = any(slider.value != 0 for slider in (self.sliderX, self.sliderY, self.sliderZ,
                                                                 self.sliderPitch, self.sliderRoll, self.sliderYaw))

        # =======================================================
        # BARRERA DE SEGURIDAD INTERLOCK (Anti-Error Humano)
        # =======================================================
        if fixed_rtstruct and moving_rtstruct:
            if fixed_rtstruct.GetID() == moving_rtstruct.GetID():
                slicer.util.errorDisplay(
                    "CRITICAL ERROR: El set de estructuras fijas (Current) y móviles (Prev) no pueden ser el mismo.\n\n"
                    "Por seguridad, el proceso se ha detenido para evitar deformar las estructuras actuales.",
                    windowTitle="Validación Interlock"
                )
                return

        try:
            # Mensajes de estado dinámicos
            if use_manual_only:
                slicer.util.showStatusMessage("Applying Manual Alignment & Resampling Dose...")
            elif use_deformable:
                slicer.util.showStatusMessage("Running Deformable Registration...")
            else:
                slicer.util.showStatusMessage("Running Rigid Registration...")

            # =======================================================
            # 2. LLAMAR A LA LÓGICA (obtenemos dosis, matriz y boost)
            # =======================================================
            # ACTUALIZADO: Ahora recibe el boost y devuelve 3 variables
            aligned_dose_node, transform_node, aligned_boost_node = self.logic.runFastRegistration(
                fixed_ct=fixed_ct,
                moving_ct=moving_ct,
                moving_dose=moving_dose,
                fixed_dose=fixed_dose,
                use_deformable=use_deformable,
                use_affine=use_affine,
                manual_transform=self.manual_transform_node,
                use_manual_only=use_manual_only,
                moving_boost_dose=boost_rt1_node,
                roi_bounds=roi_bounds,
                quality=self.quality_combobox.itemData(self.quality_combobox.currentIndex),
                manually_adjusted=manually_adjusted
            )

            if not aligned_dose_node:
                # Cancelled: nothing was changed in the scene
                slicer.util.showStatusMessage("Registration cancelled.")
                return
            self._registration_description = self.logic.registrationDescription(
                use_manual_only, use_affine, use_deformable, roi_bounds is not None)

            # =======================================================
            # 2.5 ALINEAR, DIFERENCIAR Y RENOMBRAR ESTRUCTURAS MÓVILES
            # =======================================================
            moving_rtstruct = self.moving_rtstruct_selector.currentNode()

            if moving_rtstruct and transform_node:
                # A. Aplicar la matriz matemática a las estructuras móviles
                moving_rtstruct.SetAndObserveTransformNodeID(transform_node.GetID())

                # B. Diferenciación Visual: Contornos huecos
                display_node = moving_rtstruct.GetDisplayNode()
                if display_node:
                    display_node.SetVisibility(True)
                    display_node.SetVisibility2D(True)
                    self._applyPreviousStructuresStyle(moving_rtstruct)

                # C. MAGIA PARA EL DVH: Renombrar los segmentos internos
                segmentation = moving_rtstruct.GetSegmentation()
                for i in range(segmentation.GetNumberOfSegments()):
                    segment_id = segmentation.GetNthSegmentID(i)
                    segment = segmentation.GetSegment(segment_id)
                    current_name = segment.GetName()

                    # Evitar que se agregue _PREV múltiples veces si el usuario registra dos veces
                    if not current_name.endswith("_PREV"):
                        segment.SetName(current_name + "_PREV")

                # D. Renombrar el nodo padre para que en la interfaz también sea obvio
                parent_name = moving_rtstruct.GetName()
                if not parent_name.endswith("_REGISTERED"):
                    moving_rtstruct.SetName(parent_name + "_REGISTERED")

            # =======================================================
            # 3. MAGIA UX: Asignación al Paso 2 (Panel Resampled)
            # =======================================================
            self._updateDoseInputs()  # The selectors only accept volumes marked as dose
            self.dose_a_selector.setCurrentNode(aligned_dose_node)
            self.dose_b_selector.setCurrentNode(fixed_dose)

            # Resampled RT1 boost (not shown in the UI) and the boost it was made from
            self._hidden_boost_a_node = aligned_boost_node
            self._registered_boost_a_node = boost_rt1_node
            self._alignment_pending = False

            # The box is only needed to register; its position is kept to repeat the registration
            self._setRoiVisible(False)

            # Restaurar la estructura que el usuario estaba visualizando
            if estructura_visualizacion_activa:
                self.rtstruct_selector.setCurrentNode(estructura_visualizacion_activa)

            slicer.util.showStatusMessage("Registration and Dose resampling completed!")
            slicer.util.infoDisplay(
                "Successful alignment.\n\n" + self.logic.registrationSummary() + "Look for the new Dose volumes with the suffix '_Resampled' in your Base Dose (RT1) list to perform the calculation.",
                windowTitle="RadReirradiation FastReg")

        except Exception as e:
            slicer.util.errorDisplay(f"Error during image registration:\n{str(e)}",
                                     windowTitle="RadReirradiation Error")


    def onRTStructSelected(self, node):
        """Conecta las estructuras a la tabla usando la visualización nativa de SlicerRT"""
        if node:
            # 1. Conectamos el nodo directamente a la tabla
            self.segments_table.setSegmentationNode(node)

            # 2. Aseguramos el interruptor maestro y ajustamos la estética clínica
            display_node = node.GetDisplayNode()
            if display_node:
                display_node.SetVisibility(True)
                display_node.SetVisibility2D(True)

                # =======================================================
                # 3. MAGIA LÓGICA: ¿Es la estructura fija o la móvil?
                # =======================================================
                if node.GetTransformNodeID() or node == self._previousStructures():
                    # RT1: hollow contours, dashed when possible
                    self._applyPreviousStructuresStyle(node)
                    slicer.util.showStatusMessage("Showing Previous Structures (Outline)")
                else:
                    # RT2: solid contours without fill
                    self._applyCurrentStructuresStyle(node)
                    slicer.util.showStatusMessage("Showing Current Structures (Solid contours)")

        else:
            # Si se selecciona "None", vaciamos la tabla
            self.segments_table.setSegmentationNode(None)

    def _setStructuresVisible(self, segmentation_nodes, visible):
        for node in segmentation_nodes:
            display_node = node.GetDisplayNode()
            if display_node:
                # The parent node stays on (the segments table needs it); only the segments change
                display_node.SetVisibility(True)
                display_node.SetAllSegmentsVisibility(visible)

    _STRUCTURE_GROUPS = {"ALL": "All Structures", "RT1": "RT1 (Previous)", "RT2": "RT2 (Current)"}

    def _structureGroupNodes(self, key):
        if key == "ALL":
            return list(slicer.util.getNodesByClass("vtkMRMLSegmentationNode"))
        node = (self.moving_rtstruct_selector if key == "RT1" else self.fixed_rtstruct_selector).currentNode()
        return [node] if node else []

    @staticmethod
    def _anyStructureVisible(segmentation_nodes):
        for node in segmentation_nodes:
            display_node = node.GetDisplayNode()
            if display_node and display_node.GetVisibility():
                segmentation = node.GetSegmentation()
                if any(display_node.GetSegmentVisibility(segmentation.GetNthSegmentID(i))
                       for i in range(segmentation.GetNumberOfSegments())):
                    return True
        return False

    def onToggleStructures(self, key):
        """Hides the structures of the group if any of them is visible; otherwise shows them all."""
        nodes = self._structureGroupNodes(key)
        visible = not self._anyStructureVisible(nodes)
        self._setStructuresVisible(nodes, visible)
        self._updateVisibilityButtons()
        slicer.util.showStatusMessage(f"{self._STRUCTURE_GROUPS[key]}: {'visible' if visible else 'hidden'}")

    def _updateVisibilityButtons(self, caller=None, event=None):
        """Each button shows the action it will do. The eye icons of the table also change the state."""
        if not hasattr(self, 'visibility_buttons'):
            return
        display_nodes = [n.GetDisplayNode() for n in self._structureGroupNodes("ALL") if n.GetDisplayNode()]
        if display_nodes != self._observed_display_nodes:
            for display_node in self._observed_display_nodes:
                self.removeObserver(display_node, vtk.vtkCommand.ModifiedEvent, self._updateVisibilityButtons)
            for display_node in display_nodes:
                self.addObserver(display_node, vtk.vtkCommand.ModifiedEvent, self._updateVisibilityButtons)
            self._observed_display_nodes = display_nodes
        for key, button in self.visibility_buttons.items():
            nodes = self._structureGroupNodes(key)
            hide = self._anyStructureVisible(nodes)
            button.setText(f"{'Hide' if hide else 'Show'} {self._STRUCTURE_GROUPS[key]}")
            color = "#bdc3c7" if not nodes else ("#34495e" if hide else "#27ae60")
            button.setStyleSheet(f"background-color: {color}; color: white; padding: 5px;")
            button.setEnabled(bool(nodes))

    def _isFastLoaded(self, segmentation_node):
        return bool(segmentation_node.GetAttribute(self.logic.STRUCT_UID_ATTRIBUTE))

    def _previousStructures(self):
        """RT1 structure set, or None if it is missing or also assigned to RT2."""
        node = self.moving_rtstruct_selector.currentNode()
        return node if node and node != self.fixed_rtstruct_selector.currentNode() else None

    def _applyPreviousStructuresStyle(self, node):
        """Hollow contours that tell RT1 structures apart from RT2 ones."""
        display_node = node.GetDisplayNode()
        if display_node:
            dashed = self._dashed_contours.isActive(node)
            display_node.SetVisibility2DFill(False)
            # The dashed contours replace the solid outline of Slicer
            display_node.SetVisibility2DOutline(not dashed)
            # Without dashes, a thicker line is what tells RT1 apart
            display_node.SetSliceIntersectionThickness(2 if dashed else 4)

    def _applyCurrentStructuresStyle(self, node):
        """Solid contours without fill for RT2."""
        display_node = node.GetDisplayNode()
        if display_node:
            display_node.SetVisibility2DFill(False)
            display_node.SetVisibility2DOutline(True)
            display_node.SetOpacity2DOutline(1.0)
            display_node.SetSliceIntersectionThickness(2)

    def _updatePreviousContours(self):
        if not hasattr(self, '_dashed_contours'):
            return  # The interface is still being built
        node = self._previousStructures()
        self._dashed_contours.setNode(node)
        if node:
            self._applyPreviousStructuresStyle(node)
        current = self.fixed_rtstruct_selector.currentNode()
        if current:
            self._applyCurrentStructuresStyle(current)

    def _attachPreviousStructuresToManualAlignment(self):
        """Moves the RT1 structures together with the RT1 CT during pre-alignment, also when they were already
        registered. The dose of that registration stops matching them, see _alignment_pending."""
        node = self._previousStructures()
        if not node:
            return
        node.SetAndObserveTransformNodeID(self.manual_transform_node.GetID())
        self._applyPreviousStructuresStyle(node)

    def _blockedByPendingAlignment(self):
        """Warns and returns True if RT1 structures would be evaluated on a dose that was not moved with them."""
        node = self._previousStructures()
        if not self._alignment_pending or not node or not self._anyStructureVisible([node]):
            return False
        slicer.util.warningDisplay(
            "The RT1 alignment was changed and the dose has not been registered again, so the RT1 structures "
            "do not match the dose.\n\nRun the registration in Panel 2 and calculate the EQD2 again, "
            "or hide the RT1 structures.", windowTitle="Registration Pending")
        return True

    def autoSelectLatestRTStruct(self):
        """
        Sincroniza el selector del Panel 2 con el RTSTRUCT del plan actual (Fijo)
        determinado por el Panel 1, asegurando que los menús desplegables
        estén actualizados mediante processEvents.
        """
        import slicer

        # 1. Forzamos a la interfaz de Slicer a procesar las nuevas etiquetas de paciente
        slicer.app.processEvents()

        # 2. Tomamos el nodo que el Panel 1 ya identificó inteligentemente como el plan "CURRENT"
        curr_node = self.fixed_rtstruct_selector.currentNode() if hasattr(self, 'fixed_rtstruct_selector') else None

        # 3. Lo asignamos al Panel 2
        if curr_node and hasattr(self, 'rtstruct_selector'):
            self.rtstruct_selector.setCurrentNode(curr_node)

    @staticmethod
    def _defaultRole(structure_name):
        """Initial role in the biological table: Tumor if the name contains CTV, GTV or PTV (any case), else OAR."""
        upper = structure_name.upper()
        return "Tumor" if any(target in upper for target in ("CTV", "GTV", "PTV")) else "OAR"

    def onLoadStructuresForBiology(self):
        self.resetResultsDisplay()

        segmentation_nodes = list(slicer.util.getNodesByClass("vtkMRMLSegmentationNode"))
        if not segmentation_nodes:
            slicer.util.warningDisplay("No RTSTRUCTs found in the scene.")
            return

        self.bio_table.setRowCount(0)
        row = 0

        for segmentation_node in segmentation_nodes:
            segmentation = segmentation_node.GetSegmentation()
            display_node = segmentation_node.GetDisplayNode()

            if not display_node:
                continue

            for i in range(segmentation.GetNumberOfSegments()):
                segment_id = segmentation.GetNthSegmentID(i)

                if display_node.GetSegmentVisibility(segment_id):
                    segment_name = segmentation.GetSegment(segment_id).GetName()
                    self.bio_table.insertRow(row)

                    # Columna 0: Nombre de la estructura
                    name_item = qt.QTableWidgetItem(segment_name)
                    name_item.setFlags(name_item.flags() & ~qt.Qt.ItemIsEditable)
                    self.bio_table.setItem(row, 0, name_item)

                    # Columna 1: Menú de Rol
                    role_combo = qt.QComboBox()
                    role_combo.addItems(["OAR", "Tumor"])
                    role_combo.setStyleSheet("background-color: white; color: black;")
                    self.bio_table.setCellWidget(row, 1, role_combo)

                    # Columna 2: Valor Alfa/Beta
                    alpha_beta_spinbox = qt.QDoubleSpinBox()
                    alpha_beta_spinbox.setDecimals(1)
                    alpha_beta_spinbox.setRange(1.0, 30.0)
                    alpha_beta_spinbox.setSingleStep(0.5)
                    alpha_beta_spinbox.setValue(3.0)
                    alpha_beta_spinbox.setStyleSheet("background-color: white; color: black;")
                    self.bio_table.setCellWidget(row, 2, alpha_beta_spinbox)

                    # Columna 3: Recuperación (%) (NUEVO)
                    recovery_spinbox = qt.QSpinBox()
                    recovery_spinbox.setRange(0, 100)
                    recovery_spinbox.setSingleStep(10)  # Saltos de 10%
                    recovery_spinbox.setSuffix(" %")
                    recovery_spinbox.setValue(0)  # Clínicamente conservador por defecto
                    recovery_spinbox.setStyleSheet("background-color: white; color: black;")
                    self.bio_table.setCellWidget(row, 3, recovery_spinbox)

                    # Columna 4: Menú de Prioridad (Antes era la 3)
                    priority_combo = qt.QComboBox()
                    priority_combo.addItems(["OAR", "Tumor"])
                    priority_combo.setStyleSheet("background-color: #ecf0f1; color: black;")
                    self.bio_table.setCellWidget(row, 4, priority_combo)

                    # Conexión dinámica (Ahora enviamos 4 widgets)
                    role_combo.connect("currentTextChanged(QString)",
                                       lambda text, r_combo=role_combo, p_combo=priority_combo,
                                              ab_spin=alpha_beta_spinbox, rec_spin=recovery_spinbox:
                                       self.onRoleStyleUpdate(text, r_combo, p_combo, ab_spin, rec_spin))

                    # Rol inicial según el nombre. Va después de la conexión para que también se apliquen
                    # alfa/beta, recuperación y estilos; el usuario puede cambiarlo después
                    role_combo.setCurrentText(self._defaultRole(segment_name))
                    row += 1

        if row > 0:
            # Ajustar el ancho de las columnas para que se vea estético
            self.bio_table.horizontalHeader().setSectionResizeMode(0, qt.QHeaderView.Stretch)
            self.bio_table.horizontalHeader().setSectionResizeMode(1, qt.QHeaderView.ResizeToContents)
            self.bio_table.horizontalHeader().setSectionResizeMode(2, qt.QHeaderView.ResizeToContents)
            self.bio_table.horizontalHeader().setSectionResizeMode(3, qt.QHeaderView.ResizeToContents)
            self.bio_table.horizontalHeader().setSectionResizeMode(4, qt.QHeaderView.ResizeToContents)
            slicer.util.showStatusMessage(f"Success: {row} structures loaded for biological setup.")
        else:
            slicer.util.warningDisplay("No visible structures found. Please turn on the 'eye' icon.")

    def onRoleStyleUpdate(self, text, r_combo, p_combo, ab_spinbox, rec_spinbox):
        """Actualiza estilos, valores alfa/beta, recuperación y prioridades."""
        if text == "Tumor":
            # Ajustes Rol y Alfa/Beta
            r_combo.setStyleSheet("background-color: #fdf2e9; color: #d35400; font-weight: bold;")
            ab_spinbox.setValue(10.0)
            ab_spinbox.setStyleSheet("background-color: #fdf2e9; color: #d35400; font-weight: bold;")

            # Seguridad: Forzar recuperación a 0% para el tumor y bloquear casilla
            rec_spinbox.setValue(0)
            rec_spinbox.setEnabled(False)
            rec_spinbox.setStyleSheet("background-color: #ecf0f1; color: #7f8c8d;")  # Tono gris deshabilitado

            # Ajustes Prioridad
            p_combo.setCurrentText("OAR")
            p_combo.setStyleSheet("background-color: #fdf2e9; color: #d35400;")
        else:
            # Ajustes Rol y Alfa/Beta
            r_combo.setStyleSheet("background-color: white; color: black; font-weight: normal;")
            ab_spinbox.setValue(3.0)
            ab_spinbox.setStyleSheet("background-color: white; color: black; font-weight: normal;")

            # Habilitar recuperación para OARs
            rec_spinbox.setEnabled(True)
            rec_spinbox.setStyleSheet("background-color: white; color: black;")

            # Ajustes Prioridad
            p_combo.setCurrentText("OAR")
            p_combo.setStyleSheet("background-color: #ecf0f1; color: black;")

    def getBiologicalConfiguration(self):
        """Extrae la configuración biológica completa fila por fila."""
        bio_config = {}

        for row in range(self.bio_table.rowCount):
            name_item = self.bio_table.item(row, 0)
            if not name_item:
                continue
            structure_name = name_item.text()

            # Extraer variables de las celdas
            role_widget = self.bio_table.cellWidget(row, 1)
            ab_widget = self.bio_table.cellWidget(row, 2)
            rec_widget = self.bio_table.cellWidget(row, 3)  # <-- Nueva extracción
            priority_widget = self.bio_table.cellWidget(row, 4)

            # Extraer texto/valores de los widgets
            role_selected = role_widget.currentText if role_widget else "OAR"
            alpha_beta_val = ab_widget.value if ab_widget else 3.0
            recovery_percent = rec_widget.value if rec_widget else 0  # <-- Porcentaje (0 a 100)
            priority_selected = priority_widget.currentText if priority_widget else "OAR"

            # Guardar en el diccionario maestro
            bio_config[structure_name] = {
                "role": role_selected,
                "alpha_beta": alpha_beta_val,
                "recovery_percent": recovery_percent,
                "priority": priority_selected
            }

        return bio_config

    def onCalculateMetrics(self):
        """Calcula métricas forzando la actualización de los datos de dosis visibles (Soporta Dxcc)"""
        if self._blockedByPendingAlignment():
            return

        # Identificar el volumen activo en el visor rojo
        layoutManager = slicer.app.layoutManager()
        sliceWidget = layoutManager.sliceWidget('Red')
        compositeNode = sliceWidget.sliceLogic().GetSliceCompositeNode()

        # IMPORTANTE: Tomamos el volumen del Foreground (lo que estás viendo)
        foreground_id = compositeNode.GetForegroundVolumeID()
        if not foreground_id:
            slicer.util.warningDisplay(
                "There is no active volume in the foreground layer. Make sure you have the dose map selected.")
            return

        self._calculateMetrics(slicer.mrmlScene.GetNodeByID(foreground_id))

    def _calculateMetrics(self, eqd2_dose_node):
        """Fills the metrics table with the DMax and DMean of the visible structures in the given dose."""
        import numpy as np

        slicer.util.showStatusMessage(f"Calculating about: {eqd2_dose_node.GetName()}...")
        slicer.app.processEvents()

        # ==========================================================
        # LECTURA DEL UI Y CONFIGURACIÓN DE LA TABLA
        # ==========================================================
        # Leemos el volumen (en cc) que el usuario quiere para el DMax
        dmax_cc = self.dmax_volume_spinbox.value

        # Cambiamos dinámicamente el título de la columna en la tabla
        if dmax_cc == 0.0:
            self.metrics_table.setHorizontalHeaderLabels(["Structure Name", "Absolute DMax", "DMean (Gy)"])
        else:
            self.metrics_table.setHorizontalHeaderLabels(["Structure Name", f"DMax {dmax_cc}cc", "DMean (Gy)"])

        # CÁLCULO FÍSICO: Tamaño del Vóxel en centímetros cúbicos (cc)
        spacing = eqd2_dose_node.GetSpacing()
        voxel_volume_cc = (spacing[0] * spacing[1] * spacing[2]) / 1000.0

        # ==========================================================
        # ESCÁNER GLOBAL: Buscamos TODOS los sets de estructuras
        # ==========================================================
        segmentation_nodes = list(slicer.util.getNodesByClass("vtkMRMLSegmentationNode"))
        if not segmentation_nodes:
            slicer.util.warningDisplay("No RTSTRUCTs found in the scene.")
            return

        self.metrics_table.setRowCount(0)
        row = 0

        # EXTRAER LA MATRIZ DE DOSIS ACTUALIZADA
        dose_array = slicer.util.arrayFromVolume(eqd2_dose_node)

        # Recorremos cada set de estructuras encontrado
        for segmentation_node in segmentation_nodes:
            segmentation = segmentation_node.GetSegmentation()
            display_node = segmentation_node.GetDisplayNode()

            if not display_node:
                continue

            # Recorremos los órganos internos de este set
            for i in range(segmentation.GetNumberOfSegments()):
                segment_id = segmentation.GetNthSegmentID(i)

                # EL EMBUDO: Solo pasan las estructuras con el "ojito" encendido
                if display_node.GetSegmentVisibility(segment_id):
                    segment_name = segmentation.GetSegment(segment_id).GetName()

                    segment_array = slicer.util.arrayFromSegmentBinaryLabelmap(segmentation_node, segment_id,
                                                                               eqd2_dose_node)

                    if segment_array is not None:
                        organ_dose_values = dose_array[segment_array > 0]
                        if len(organ_dose_values) > 0:

                            # ==========================================================
                            # LA MAGIA: CÁLCULO DEL D_xcc (Dosis que cubre X volumen)
                            # ==========================================================
                            if dmax_cc == 0.0:
                                # Dosis Máxima Absoluta (el clásico ruido de 1 solo vóxel)
                                calculated_dmax = np.max(organ_dose_values)
                            else:
                                # 1. Ordenar todas las dosis de ESTE órgano de mayor a menor
                                sorted_doses = np.sort(organ_dose_values)[::-1]

                                # 2. ¿Cuántos vóxeles físicos se necesitan para formar esos "cc"?
                                required_voxels = int(np.round(dmax_cc / voxel_volume_cc))

                                # 3. Encontramos el índice en el arreglo.
                                # Restamos 1 porque los índices en Python empiezan en 0.
                                idx = max(0, required_voxels - 1)

                                # 4. Seguro contra fallos: Si el órgano entero (ej. quiasma) es más pequeño
                                # que el volumen pedido (ej. 2cc), simplemente reportamos la dosis mínima del órgano entero.
                                if idx >= len(sorted_doses):
                                    idx = len(sorted_doses) - 1

                                calculated_dmax = sorted_doses[idx]

                            mean_dose = np.mean(organ_dose_values)

                            self.metrics_table.insertRow(row)
                            self.metrics_table.setItem(row, 0, qt.QTableWidgetItem(segment_name))

                            item_max = qt.QTableWidgetItem(f"{calculated_dmax:.2f}")
                            item_max.setTextAlignment(qt.Qt.AlignCenter)
                            self.metrics_table.setItem(row, 1, item_max)

                            item_mean = qt.QTableWidgetItem(f"{mean_dose:.2f}")
                            item_mean.setTextAlignment(qt.Qt.AlignCenter)
                            self.metrics_table.setItem(row, 2, item_mean)

                            row += 1

        slicer.util.showStatusMessage(f"Metrics generated successfully with DMax at {dmax_cc}cc!")
        self._metrics_dose = (eqd2_dose_node.GetID(), eqd2_dose_node.GetName())
        self.exportPdfButton.enabled = True #habilitar exportacion de PDF

    def onGenerateDVH(self):
        """Genera el DVH con Zoom Clínico, ejes acotados (sin zoom al vacío) y leyenda fuera de la gráfica"""
        if self._blockedByPendingAlignment():
            return
        import numpy as np
        import vtk

        layoutManager = slicer.app.layoutManager()
        sliceWidget = layoutManager.sliceWidget('Red')
        compositeNode = sliceWidget.sliceLogic().GetSliceCompositeNode()

        foreground_id = compositeNode.GetForegroundVolumeID()
        if not foreground_id:
            slicer.util.warningDisplay("There is no active volume in the foreground layer.")
            return

        eqd2_dose_node = slicer.mrmlScene.GetNodeByID(foreground_id)
        is_absolute_volume = (self.dvh_y_axis_combo.currentText == "Absolute Volume (cc)")

        # CÁLCULO FÍSICO
        # GetSpacing devuelve (dx, dy, dz) en milímetros.

        spacing = eqd2_dose_node.GetSpacing()
        # Volumen = (dx * dy * dz) en mm³. Dividimos entre 1000 para pasar a cc (cm³).
        voxel_volume_cc = (spacing[0] * spacing[1] * spacing[2]) / 1000.0

        # Dejamos de observar la gráfica anterior antes de borrarla
        old_chart = getattr(self, '_dvh_chart_node', None)
        if old_chart is not None:
            self.removeObserver(old_chart, vtk.vtkCommand.ModifiedEvent, self._onDvhChartModified)
            self._dvh_chart_node = None

        # LIMPIEZA PROFUNDA (GARBAGE COLLECTOR)
        nodes_to_delete = slicer.util.getNodesByClass("vtkMRMLPlotChartNode") + \
                          slicer.util.getNodesByClass("vtkMRMLTableNode") + \
                          slicer.util.getNodesByClass("vtkMRMLPlotSeriesNode")
        for node in nodes_to_delete:
            if "DVH" in node.GetName():
                slicer.mrmlScene.RemoveNode(node)
        # Series de curvas creadas en el DVH anterior (llevan el nombre del órgano, no "DVH")
        for node_id in getattr(self, '_dvh_series_ids', []):
            node = slicer.mrmlScene.GetNodeByID(node_id)
            if node is not None:
                slicer.mrmlScene.RemoveNode(node)
        self._dvh_series_ids = []
        self._dvh_report = None

        # ==========================================================
        # 1. RECOLECCIÓN DE DATOS: Escanear todas las estructuras
        # ==========================================================
        dose_array = slicer.util.arrayFromVolume(eqd2_dose_node)
        segmentation_nodes = list(slicer.util.getNodesByClass("vtkMRMLSegmentationNode"))
        if not segmentation_nodes:
            return

        arrays_visibles = []
        curvas_a_dibujar = []
        # Recorremos cada set de estructuras encontrado
        for segmentation_node in segmentation_nodes:
            segmentation = segmentation_node.GetSegmentation()
            display_node = segmentation_node.GetDisplayNode()
            if not display_node: continue

            for i in range(segmentation.GetNumberOfSegments()):
                segment_id = segmentation.GetNthSegmentID(i)

                if display_node.GetSegmentVisibility(segment_id):
                    segment_array = slicer.util.arrayFromSegmentBinaryLabelmap(segmentation_node, segment_id,
                                                                               eqd2_dose_node)
                    if segment_array is None: continue

                    organ_dose_values = dose_array[segment_array > 0]
                    total_voxels = len(organ_dose_values)
                    if total_voxels == 0: continue

                    # Guardamos los voxeles en la "bolsa gigante" para el zoom inteligente
                    arrays_visibles.append(organ_dose_values)

                    # Guardamos los valores ordenados: la curva se construye después, cuando
                    # conocemos el rango de dosis clínicamente relevante de todas las estructuras.
                    sorted_values = np.sort(organ_dose_values)
                    max_dose = float(sorted_values[-1])
                    # D0.1%: excluye los pocos vóxeles singulares pegados a las fuentes de braquiterapia
                    d_01pct = float(np.percentile(sorted_values, 99.9))

                    segment_name = segmentation.GetSegment(segment_id).GetName()
                    color = segmentation.GetSegment(segment_id).GetColor()

                    curvas_a_dibujar.append({
                        'name': segment_name,
                        'color': color,
                        # Same convention as the contours: RT1 dashed, RT2 solid
                        'previous': (segmentation_node == self._previousStructures()
                                     or segment_name.endswith("_PREV")),
                        'sorted': sorted_values,
                        'total': total_voxels,
                        'max': max_dose,
                        'd01': d_01pct
                    })

        if not arrays_visibles:
            return

        # ==========================================================
        # 2. LA MAGIA: CÁLCULO DEL ZOOM CLÍNICO BASADO EN MASA VOLUMÉTRICA
        # ==========================================================
        # Unimos todos los voxeles de todos los órganos encendidos
        pool_global = np.concatenate(arrays_visibles)
        dosis_max_global = float(np.max(pool_global))

        # Al tomar el percentil 95 de la masa total, ignoramos la pequeña zona de la semilla de braquiterapia
        # y nos anclamos exactamente en la dosis clínica relevante (OARs y PTV).
        dosis_zoom_clinico = float(np.percentile(pool_global, 95)) * 1.25  # 25% de espacio a la derecha
        dosis_zoom_clinico = max(1.0, min(dosis_zoom_clinico, dosis_max_global * 1.05))

        # Límite máximo del eje de dosis: D0.1% de la estructura más caliente (+20%).
        # En braquiterapia los vóxeles junto a la fuente pueden llegar a miles de Gy y aplastarían
        # todas las curvas; por encima de este límite la curva se corta (sin caída artificial a 0).
        dosis_limite_eje = max(c['d01'] for c in curvas_a_dibujar) * 1.2
        dosis_limite_eje = min(dosis_limite_eje, dosis_max_global * 1.05)
        dosis_limite_eje = max(dosis_limite_eje, dosis_zoom_clinico)

        bin_width = max(0.1, dosis_limite_eje / 5000.0)
        dose_bins = np.arange(0, dosis_limite_eje + bin_width, bin_width)
        # Niveles de volumen (cada 0.5%) para añadir vértices en los tramos casi verticales:
        # VTK solo muestra el tooltip si el cursor está cerca de un VÉRTICE de la curva,
        # y en caídas bruscas los puntos de dosis cada 0.1 Gy quedan muy separados en el eje Y.
        fracciones_volumen = np.arange(0.005, 1.0, 0.005)
        for curva in curvas_a_dibujar:
            n_total = curva['total']
            idx_niveles = n_total - np.ceil(fracciones_volumen * n_total).astype(int)
            idx_niveles = np.clip(idx_niveles, 0, n_total - 1)
            dosis_niveles = curva['sorted'][idx_niveles]
            dosis_niveles = dosis_niveles[dosis_niveles <= dosis_limite_eje]

            # Puntos de dosis = rejilla regular + dosis de cada nivel de volumen (ordenados)
            dosis_puntos = np.unique(np.concatenate([dose_bins, dosis_niveles]))

            # Volumen que recibe >= d (DVH acumulado exacto con búsqueda binaria)
            cum_voxels = n_total - np.searchsorted(curva['sorted'], dosis_puntos, side='left')
            if is_absolute_volume:
                curva['vols'] = cum_voxels * voxel_volume_cc
            else:
                curva['vols'] = (cum_voxels / curva['total']) * 100.0
            # Recortamos los puntos después de que la curva llega a 0 (dejamos uno para cerrar)
            n_validos = int(np.count_nonzero(cum_voxels)) + 1
            curva['bins'] = dosis_puntos[:n_validos]
            curva['vols'] = curva['vols'][:n_validos]

        # ==========================================================
        # 3. DIBUJAR LA GRÁFICA EN SLICER
        # ==========================================================
        plotChartNode = slicer.mrmlScene.AddNewNodeByClass("vtkMRMLPlotChartNode", "DVH_EQD2_Chart")
        plotChartNode.SetTitle(f"Dose Volume Histogram ({eqd2_dose_node.GetName()})")
        plotChartNode.SetXAxisTitle("Dose EQD2 (Gy)")

        if is_absolute_volume:
            plotChartNode.SetYAxisTitle("Absolute Volume (cc)")
        else:
            plotChartNode.SetYAxisTitle("Relative Volume (%)")

        max_volumen_eje = 0.0
        for curva in curvas_a_dibujar:
            tableNode = slicer.mrmlScene.AddNewNodeByClass("vtkMRMLTableNode", f"DVH_Data_{curva['name']}")
            dose_col = vtk.vtkDoubleArray()
            dose_col.SetName("Dose")
            vol_col = vtk.vtkDoubleArray()
            vol_col.SetName("Volume")

            # Llenamos la tabla con la curva completa
            for d, v in zip(curva['bins'], curva['vols']):
                dose_col.InsertNextValue(d)
                vol_col.InsertNextValue(v)
            if len(curva['vols']) > 0:
                max_volumen_eje = max(max_volumen_eje, float(curva['vols'][0]))

            tableNode.AddColumn(dose_col)
            tableNode.AddColumn(vol_col)

            seriesNode = slicer.mrmlScene.AddNewNodeByClass("vtkMRMLPlotSeriesNode", curva['name'])
            self._dvh_series_ids.append(seriesNode.GetID())
            seriesNode.SetAndObserveTableNodeID(tableNode.GetID())
            seriesNode.SetXColumnName("Dose")
            seriesNode.SetYColumnName("Volume")

            # Usamos Scatter para GARANTIZAR que los tooltips funcionen con el ratón
            seriesNode.SetPlotType(slicer.vtkMRMLPlotSeriesNode.PlotTypeScatter)
            seriesNode.SetMarkerStyle(slicer.vtkMRMLPlotSeriesNode.MarkerStyleNone)
            seriesNode.SetColor(curva['color'][0], curva['color'][1], curva['color'][2])
            seriesNode.SetLineWidth(2)
            seriesNode.SetLineStyle(slicer.vtkMRMLPlotSeriesNode.LineStyleDash if curva['previous']
                                    else slicer.vtkMRMLPlotSeriesNode.LineStyleSolid)

            plotChartNode.AddAndObservePlotSeriesNodeID(seriesNode.GetID())

        # Largest legend font: _fitDvhLegend reduces it if the structures do not fit in the plot view
        n_curvas = len(curvas_a_dibujar)
        self._dvh_legend_max_font = 14 if n_curvas <= 10 else 12
        plotChartNode.SetLegendFontSize(self._dvh_legend_max_font)

        # ==========================================================
        # 4. LÍMITES DE NAVEGACIÓN Y ZOOM CLÍNICO
        # ==========================================================
        # Ningún zoom ni desplazamiento puede salir de [0, dosis máxima] x [0, volumen máximo]
        if is_absolute_volume:
            y_limite = max(0.1, max_volumen_eje * 1.05)
        else:
            y_limite = 105.0
        self._dvh_x_limit = dosis_limite_eje
        self._dvh_y_limit = y_limite
        self._dvh_clinical_x = dosis_zoom_clinico

        plotChartNode.SetXAxisRangeAuto(False)
        plotChartNode.SetXAxisRange(0, dosis_zoom_clinico)
        plotChartNode.SetYAxisRangeAuto(False)
        plotChartNode.SetYAxisRange(0, y_limite)

        layoutManager.setLayout(slicer.vtkMRMLLayoutNode.SlicerLayoutFourUpPlotView)
        plotWidget = layoutManager.plotWidget(0)
        plotViewNode = plotWidget.mrmlPlotViewNode()
        plotViewNode.SetPlotChartNodeID(plotChartNode.GetID())

        self._dvh_chart_node = plotChartNode
        self._dvh_report = {
            "dose": (eqd2_dose_node.GetID(), eqd2_dose_node.GetName()),
            "y_title": plotChartNode.GetYAxisTitle(),
            "curves": [{key: c[key] for key in ("name", "color", "previous", "bins", "vols")}
                       for c in curvas_a_dibujar],
        }
        self.exportPdfButton.enabled = True  # The metrics table is calculated on export if it is missing
        self.addObserver(plotChartNode, vtk.vtkCommand.ModifiedEvent, self._onDvhChartModified)

        self.applyDvhLegendStyle()
        self._installDvhWheelZoom()
        self._onDvhViewResized()  # The plot view gets its final size after the layout change

        if dosis_max_global > dosis_limite_eje:
            slicer.util.showStatusMessage(
                f"DVH generated. Dose axis limited to {dosis_limite_eje:.1f} Gy "
                f"(absolute Dmax {dosis_max_global:.1f} Gy, near-source voxels excluded).")
        else:
            slicer.util.showStatusMessage("DVH Successfully generated with Intelligent Volumetric Zoom!")

    # ==========================================================
    # DVH: LEYENDA, ZOOM Y LÍMITES DE NAVEGACIÓN
    # ==========================================================
    def _getDvhPlotView(self):
        layoutManager = slicer.app.layoutManager()
        if layoutManager.plotViewCount < 1:
            return None
        return layoutManager.plotWidget(0).plotView()

    def applyDvhLegendStyle(self, *args):
        """Coloca la leyenda fuera de la gráfica (a la derecha), dentro, u oculta."""
        import vtk
        chart_node = getattr(self, '_dvh_chart_node', None)
        if chart_node is None or not slicer.mrmlScene.IsNodePresent(chart_node):
            return
        mode = self.dvh_legend_combo.currentIndex
        chart_node.SetLegendVisibility(mode != 2)

        plot_view = self._getDvhPlotView()
        if plot_view is None:
            return
        try:
            legend = plot_view.chart().GetLegend()
            # Fuera de la gráfica: el área de las curvas se encoge para dejarle espacio a la leyenda
            legend.SetInline(mode != 0)
            legend.SetHorizontalAlignment(vtk.vtkChartLegend.RIGHT)
            legend.SetVerticalAlignment(vtk.vtkChartLegend.TOP)
            self._fitDvhLegend()
            plot_view.scene().SetDirty(True)
            plot_view.update()
        except Exception as e:
            logging.warning(f"Could not set DVH legend position: {e}")

    DVH_LEGEND_MIN_FONT = 6

    @staticmethod
    def _dvhLegendLayout(n_items, available_height, max_font, min_font, row_height):
        """Largest font size and padding with which n_items rows fit in the available height.
        row_height(font) is the height in pixels of a line of text. VTK draws the legend with a height of
        n_items * (row height + padding) + padding."""
        for font in range(max_font, min_font - 1, -1):
            for padding in (5, 3, 1):
                if n_items * (row_height(font) + padding) + padding <= available_height:
                    return font, padding
        return min_font, 1

    def _fitDvhLegend(self):
        """Adapts the legend to the height of the plot view, so that no structure is cut off."""
        chart_node = getattr(self, '_dvh_chart_node', None)
        plot_view = self._getDvhPlotView()
        if chart_node is None or plot_view is None or not slicer.mrmlScene.IsNodePresent(chart_node):
            return
        n_items = chart_node.GetNumberOfPlotSeriesNodes()
        view_height = plot_view.scene().GetSceneHeight()
        if n_items < 1 or view_height < 1:
            return
        dpi = plot_view.scene().GetRenderer().GetRenderWindow().GetDPI()
        text_property = vtk.vtkTextProperty()
        text_property.ShallowCopy(plot_view.chart().GetLegend().GetLabelProperties())

        def row_height(font):
            text_property.SetFontSize(font)
            box = [0, 0, 0, 0]
            # Same reference text that VTK uses to compute the height of the legend rows
            if vtk.vtkTextRenderer.GetInstance().GetBoundingBox(text_property, "Tgyf", box, dpi):
                return box[3] - box[2] + 1
            return 1.4 * font * dpi / 72.0

        # The legend starts below the title of the chart
        available_height = view_height - 2.5 * chart_node.GetTitleFontSize() * dpi / 72.0
        font, padding = self._dvhLegendLayout(n_items, available_height, getattr(self, '_dvh_legend_max_font', 12),
                                              self.DVH_LEGEND_MIN_FONT, row_height)
        if chart_node.GetLegendFontSize() != font:
            chart_node.SetLegendFontSize(font)
        plot_view.chart().GetLegend().SetPadding(padding)
        # VTK caches the size of the legend and does not notice the font change
        plot_view.chart().GetLegend().Modified()

    def _onDvhViewResized(self):
        # Deferred until the plot view has its new size
        if getattr(self, '_dvh_legend_fit_pending', False):
            return
        self._dvh_legend_fit_pending = True
        qt.QTimer.singleShot(100, self._refitDvhLegend)

    def _refitDvhLegend(self):
        self._dvh_legend_fit_pending = False
        self.applyDvhLegendStyle()

    def _onDvhChartModified(self, caller=None, event=None):
        # Se difiere para no modificar el nodo dentro de su propio evento de interacción
        if getattr(self, '_dvh_clamp_pending', False):
            return
        self._dvh_clamp_pending = True
        qt.QTimer.singleShot(0, self._clampDvhAxes)

    @staticmethod
    def _clampRange(r0, r1, limit):
        """Mantiene el rango dentro de [0, limit] conservando el nivel de zoom."""
        width = r1 - r0
        if width <= 0:
            return 0.0, limit
        if width >= limit:
            return 0.0, limit
        if r0 < 0:
            r0, r1 = 0.0, width
        if r1 > limit:
            r0, r1 = limit - width, limit
        return r0, r1

    def _clampDvhAxes(self):
        self._dvh_clamp_pending = False
        chart_node = getattr(self, '_dvh_chart_node', None)
        if chart_node is None or not slicer.mrmlScene.IsNodePresent(chart_node):
            return
        x0, x1 = chart_node.GetXAxisRange()
        y0, y1 = chart_node.GetYAxisRange()
        nx0, nx1 = self._clampRange(x0, x1, self._dvh_x_limit)
        ny0, ny1 = self._clampRange(y0, y1, self._dvh_y_limit)
        tol = 1e-6
        if (abs(nx0 - x0) > tol or abs(nx1 - x1) > tol or abs(ny0 - y0) > tol or abs(ny1 - y1) > tol
                or chart_node.GetXAxisRangeAuto() or chart_node.GetYAxisRangeAuto()):
            wasModified = chart_node.StartModify()
            chart_node.SetXAxisRangeAuto(False)
            chart_node.SetYAxisRangeAuto(False)
            chart_node.SetXAxisRange(nx0, nx1)
            chart_node.SetYAxisRange(ny0, ny1)
            chart_node.EndModify(wasModified)

    def _installDvhWheelZoom(self):
        """Sustituye el zoom de rueda nativo (que pelea con los límites) por uno propio."""
        plot_view = self._getDvhPlotView()
        if plot_view is None:
            return
        if getattr(self, '_dvh_wheel_view', None) is plot_view:
            return
        try:
            if getattr(self, '_dvh_wheel_filter', None) is None:
                self._dvh_wheel_filter = _DvhWheelZoomFilter(self)
            plot_view.installEventFilter(self._dvh_wheel_filter)
            self._dvh_wheel_view = plot_view
        except Exception as e:
            logging.warning(f"Could not install DVH wheel zoom: {e}")

    def _onDvhWheel(self, event):
        """Zoom de rueda centrado en el cursor, acotado a [0, límite] en ambos ejes.
        Devuelve True si el evento fue atendido (se bloquea el zoom nativo de VTK)."""
        chart_node = getattr(self, '_dvh_chart_node', None)
        plot_view = getattr(self, '_dvh_wheel_view', None)
        if chart_node is None or plot_view is None or not slicer.mrmlScene.IsNodePresent(chart_node):
            return False

        delta = event.angleDelta().y()
        if delta == 0:
            return True
        factor = 0.85 ** (delta / 120.0)  # rueda hacia adelante = acercar

        # Posición del cursor como fracción del área de las curvas (0 = izquierda/abajo, 1 = derecha/arriba)
        fx, fy = 0.5, 0.5
        try:
            pos = event.pos() if hasattr(event, 'pos') else event.position().toPoint()
            dpr = plot_view.devicePixelRatioF() if hasattr(plot_view, 'devicePixelRatioF') else 1.0
            chart = plot_view.chart()
            p1 = chart.GetPoint1()
            p2 = chart.GetPoint2()
            px = pos.x() * dpr
            py = (plot_view.height - pos.y()) * dpr
            if p2[0] > p1[0] and p2[1] > p1[1]:
                fx = min(1.0, max(0.0, (px - p1[0]) / float(p2[0] - p1[0])))
                fy = min(1.0, max(0.0, (py - p1[1]) / float(p2[1] - p1[1])))
        except Exception:
            pass

        def zoom(r0, r1, frac, limit, min_width):
            width = r1 - r0
            anchor = r0 + frac * width
            new_width = min(limit, max(min_width, width * factor))
            return self._clampRange(anchor - frac * new_width, anchor - frac * new_width + new_width, limit)

        x0, x1 = chart_node.GetXAxisRange()
        y0, y1 = chart_node.GetYAxisRange()
        nx0, nx1 = zoom(x0, x1, fx, self._dvh_x_limit, 0.5)
        ny0, ny1 = zoom(y0, y1, fy, self._dvh_y_limit, self._dvh_y_limit * 0.01)

        wasModified = chart_node.StartModify()
        chart_node.SetXAxisRangeAuto(False)
        chart_node.SetYAxisRangeAuto(False)
        chart_node.SetXAxisRange(nx0, nx1)
        chart_node.SetYAxisRange(ny0, ny1)
        chart_node.EndModify(wasModified)
        return True

    def _setDvhXRange(self, x_max):
        chart_node = getattr(self, '_dvh_chart_node', None)
        if chart_node is None or not slicer.mrmlScene.IsNodePresent(chart_node):
            slicer.util.warningDisplay("Generate the DVH first (Show DVH).")
            return
        wasModified = chart_node.StartModify()
        chart_node.SetXAxisRangeAuto(False)
        chart_node.SetYAxisRangeAuto(False)
        chart_node.SetXAxisRange(0, x_max)
        chart_node.SetYAxisRange(0, self._dvh_y_limit)
        chart_node.EndModify(wasModified)

    def onDvhClinicalZoom(self, *args):
        self._setDvhXRange(getattr(self, '_dvh_clinical_x', 1.0))

    def onDvhFullRange(self, *args):
        self._setDvhXRange(getattr(self, '_dvh_x_limit', 1.0))

    def resetResultsDisplay(self):
        """Limpia de forma segura los datos anteriores de las métricas y el DVH."""

        # ---------------------------------------------------------
        # 1. LIMPIAR TABLA DE MÉTRICAS (Interfaz Qt)
        # ---------------------------------------------------------
        if hasattr(self, 'metrics_table') and self.metrics_table is not None:
            self.metrics_table.clearContents()
            self.metrics_table.setRowCount(0)

        # The PDF report never shows results of a previous calculation
        self._dvh_report = None
        self._metrics_dose = None
        self.exportPdfButton.enabled = False

            # ---------------------------------------------------------
        # 2. LIMPIAR EL GRÁFICO DVH (Corregido para Slicer 5+)
        # ---------------------------------------------------------
        layoutManager = slicer.app.layoutManager()
        if layoutManager:
            # Seleccionamos la ventana del gráfico
            plotWidget = layoutManager.plotWidget(0)


            # Le pedimos al "View Node" que suelte el gráfico actual
            if plotWidget and plotWidget.mrmlPlotViewNode():
                plotWidget.mrmlPlotViewNode().SetPlotChartNodeID("")

        # Vaciamos la memoria interna si el nodo del gráfico está guardado
        if hasattr(self, 'chartNode') and self.chartNode is not None:
            self.chartNode.RemoveAllPlotSeriesNodeIDs()

        # ---------------------------------------------------------
        # 3. FORZAR ACTUALIZACIÓN VISUAL
        # ---------------------------------------------------------
        # Obliga a Slicer a mostrar la pantalla en blanco antes de congelarse calculando
        slicer.app.processEvents()
        print("Interfaz limpia: Lienzo en blanco para el nuevo cálculo.")

    def onExportDICOMClicked(self):
        """Exporta la dosis EQD2 a un RTDOSE + un RTPLAN 'sombra' compatibles con Eclipse"""
        import os
        import numpy as np
        import qt
        import datetime
        import slicer

        try:
            import pydicom
            from pydicom.uid import generate_uid
        except ImportError:
            slicer.util.pip_install("pydicom")
            import pydicom
            from pydicom.uid import generate_uid

        if not hasattr(self, 'eqd2_node') or not self.eqd2_node:
            slicer.util.warningDisplay("Please calculate the EQD2 dose first.")
            return

        try:
            output_dir = qt.QFileDialog.getExistingDirectory(None, "Select Folder to Save the New EQD2 DICOM")
            if not output_dir:
                return

            slicer.util.showStatusMessage("Searching for DICOM template seamlessly...")
            slicer.app.processEvents()

            # ==========================================================
            # 3. PLAN A: Búsqueda Ninja del RTDOSE original
            # ==========================================================
            original_file_path = None
            shNode = slicer.vtkMRMLSubjectHierarchyNode.GetSubjectHierarchyNode(slicer.mrmlScene)
            db = slicer.dicomDatabase
            template_node = self.fixed_dose_selector.currentNode()
            dose_uid, study_uid = None, None

            if template_node:
                # Rastreador de atributos en jerarquía
                def find_attributes(node):
                    d_uid, s_uid = None, None
                    if node.GetAttribute("DICOM.instanceUIDs"):
                        d_uid = node.GetAttribute("DICOM.instanceUIDs").split()[0]
                    item = shNode.GetItemByDataNode(node)
                    while item:
                        if not d_uid and shNode.GetItemAttribute(item, "DICOM.instanceUIDs"):
                            d_uid = shNode.GetItemAttribute(item, "DICOM.instanceUIDs").split()[0]
                        if not s_uid and shNode.GetItemAttribute(item, "DICOM.StudyInstanceUID"):
                            s_uid = shNode.GetItemAttribute(item, "DICOM.StudyInstanceUID")
                        if d_uid and s_uid: break
                        item = shNode.GetItemParent(item)
                    return d_uid, s_uid

                dose_uid, study_uid = find_attributes(template_node)

                # Rescate desde el nodo original si el actual es remuestreado
                if not dose_uid and not study_uid:
                    base_name = template_node.GetName().replace("_Resampled", "").split(": ")[-1]
                    for v_node in slicer.util.getNodesByClass("vtkMRMLScalarVolumeNode"):
                        if v_node == template_node: continue
                        if base_name in v_node.GetName():
                            dose_uid, study_uid = find_attributes(v_node)
                            if dose_uid or study_uid: break

                # Estrategia 1: UID Directo
                if dose_uid:
                    candidate = db.fileForInstance(dose_uid)
                    if candidate and os.path.exists(candidate):
                        if pydicom.dcmread(candidate, stop_before_pixels=True).Modality == "RTDOSE":
                            original_file_path = candidate

                # Estrategia 2: Detective de Nombres
                if not original_file_path and study_uid and db.isOpen:
                    clean_name = template_node.GetName().replace("_Resampled", "").split(": ")[-1].lower().strip()
                    for series in db.seriesForStudy(study_uid):
                        instances = db.instancesForSeries(series)
                        if not instances: continue
                        path = db.fileForInstance(instances[0])
                        if path and os.path.exists(path):
                            try:
                                ds_temp = pydicom.dcmread(path, stop_before_pixels=True)
                                if ds_temp.Modality == "RTDOSE" and (
                                        clean_name in str(getattr(ds_temp, 'SeriesDescription', '')).lower()):
                                    original_file_path = path
                                    break
                            except:
                                pass

            # ==========================================================
            # 4. PLAN B: Selección Manual del RTDOSE (Red de seguridad)
            # ==========================================================
            if not original_file_path:
                msg = ("Slicer lost the DICOM metadata of the original dose.\n\n"
                       "Please manually select the ORIGINAL RTDOSE (.dcm) file of this patient to use as a template.")
                slicer.util.warningDisplay(msg)
                original_file_path = qt.QFileDialog.getOpenFileName(None, "Select the ORIGINAL RTDOSE (.dcm) file", "",
                                                                    "DICOM Files (*.dcm);;All Files (*)")
                if not original_file_path or not os.path.exists(original_file_path):
                    slicer.util.errorDisplay("Export cancelled. A valid DICOM template is required for the TPS.")
                    return
                temp_ds = pydicom.dcmread(original_file_path, stop_before_pixels=True)
                if temp_ds.Modality != "RTDOSE":
                    slicer.util.errorDisplay(
                        f"The selected file is a {temp_ds.Modality}, not an RTDOSE. Export cancelled.")
                    return

            slicer.util.showStatusMessage("Cloning DICOM template and injecting EQD2...")
            slicer.app.processEvents()

            # ==========================================================
            # 5. CARGAR PLANTILLA E INYECTAR LA NUEVA FÍSICA EQD2
            # ==========================================================
            ds = pydicom.dcmread(original_file_path)
            eqd2_array = slicer.util.arrayFromVolume(self.eqd2_node)

            frames, rows, cols = eqd2_array.shape
            ds.NumberOfFrames = frames
            ds.Rows = rows
            ds.Columns = cols

            if hasattr(ds, 'GridFrameOffsetVector') and len(ds.GridFrameOffsetVector) >= 2:
                z_step = float(ds.GridFrameOffsetVector[1]) - float(ds.GridFrameOffsetVector[0])
            else:
                z_step = self.eqd2_node.GetSpacing()[2]
            ds.GridFrameOffsetVector = [round(i * z_step, 6) for i in range(frames)]

            max_physical_dose = np.max(eqd2_array)
            bits_allocated = getattr(ds, 'BitsAllocated', 16)
            if bits_allocated == 16:
                max_int = 65534.0
                target_dtype = np.uint16
            else:
                max_int = 4294967294.0
                target_dtype = np.uint32

            if max_physical_dose > 0:
                dose_grid_scaling = max_physical_dose / max_int
                scaled_array = np.round(eqd2_array / dose_grid_scaling).astype(target_dtype)
            else:
                dose_grid_scaling = 1.0
                scaled_array = np.zeros_like(eqd2_array, dtype=target_dtype)

            ds.DoseGridScaling = dose_grid_scaling
            ds.PixelData = scaled_array.tobytes()

            # ==========================================================
            # 6. LOCALIZAR EL RTPLAN ORIGINAL (con Ninja Fallback)
            # ==========================================================
            if 'ReferencedRTPlanSequence' not in ds or len(ds.ReferencedRTPlanSequence) == 0:
                slicer.util.errorDisplay("The template RTDOSE has no Referenced RT Plan. Cannot build a shadow plan.")
                return

            plan_ref_item = ds.ReferencedRTPlanSequence[0]
            original_plan_uid = plan_ref_item.ReferencedSOPInstanceUID
            original_plan_path = db.fileForInstance(original_plan_uid)

            # Ninja Fallback para RTPLAN si Slicer perdió el track directo
            if (not original_plan_path or not os.path.exists(original_plan_path)) and study_uid and db.isOpen:
                for series in db.seriesForStudy(study_uid):
                    instances = db.instancesForSeries(series)
                    if instances:
                        path = db.fileForInstance(instances[0])
                        if path and os.path.exists(path):
                            try:
                                ds_temp = pydicom.dcmread(path, stop_before_pixels=True)
                                if ds_temp.Modality == "RTPLAN" and ds_temp.SOPInstanceUID == original_plan_uid:
                                    original_plan_path = path
                                    break
                            except:
                                pass

            if not original_plan_path or not os.path.exists(original_plan_path):
                slicer.util.warningDisplay(
                    "Could not automatically locate the original RTPLAN.\n\n"
                    "Please manually select the ORIGINAL RTPLAN (.dcm) file of this patient."
                )
                original_plan_path = qt.QFileDialog.getOpenFileName(
                    None, "Select the ORIGINAL RTPLAN (.dcm) file", "", "DICOM Files (*.dcm);;All Files (*)")
                if not original_plan_path or not os.path.exists(original_plan_path):
                    slicer.util.errorDisplay("Export cancelled. A valid RTPLAN is required to build the shadow plan.")
                    return

            plan_full_ds = pydicom.dcmread(original_plan_path, stop_before_pixels=True)
            if plan_full_ds.Modality != "RTPLAN":
                slicer.util.errorDisplay(f"The selected file is a {plan_full_ds.Modality}, not an RTPLAN.")
                return

            slicer.util.showStatusMessage("Building shadow RTPLAN...")
            slicer.app.processEvents()

            # ==========================================================
            # 6b. LOCALIZAR EL STRUCTURE SET ORIGINAL (con Ninja Fallback)
            # ==========================================================
            import shutil
            rtstruct_path = None
            if hasattr(plan_full_ds, 'ReferencedStructureSetSequence') and len(
                    plan_full_ds.ReferencedStructureSetSequence) > 0:
                rtstruct_uid = plan_full_ds.ReferencedStructureSetSequence[0].ReferencedSOPInstanceUID
                rtstruct_path = db.fileForInstance(rtstruct_uid)

                # Ninja Fallback para RTSTRUCT
                if (not rtstruct_path or not os.path.exists(rtstruct_path)) and study_uid and db.isOpen:
                    for series in db.seriesForStudy(study_uid):
                        instances = db.instancesForSeries(series)
                        if instances:
                            path = db.fileForInstance(instances[0])
                            if path and os.path.exists(path):
                                try:
                                    ds_temp = pydicom.dcmread(path, stop_before_pixels=True)
                                    if ds_temp.Modality == "RTSTRUCT" and ds_temp.SOPInstanceUID == rtstruct_uid:
                                        rtstruct_path = path
                                        break
                                except:
                                    pass

            if not rtstruct_path or not os.path.exists(rtstruct_path):
                slicer.util.warningDisplay(
                    "Could not automatically locate the original RTSTRUCT.\n\n"
                    "Please manually select the ORIGINAL Structure Set (.dcm) file of this patient.\n"
                    "Eclipse needs it to import the dose correctly."
                )
                rtstruct_path = qt.QFileDialog.getOpenFileName(
                    None, "Select the ORIGINAL RTSTRUCT (.dcm) file", "", "DICOM Files (*.dcm);;All Files (*)")
                if not rtstruct_path or not os.path.exists(rtstruct_path):
                    slicer.util.errorDisplay("Export cancelled. The RTSTRUCT is required by Eclipse.")
                    return
                temp_struct_ds = pydicom.dcmread(rtstruct_path, stop_before_pixels=True)
                if temp_struct_ds.Modality != "RTSTRUCT":
                    slicer.util.errorDisplay(f"The selected file is a {temp_struct_ds.Modality}, not an RTSTRUCT.")
                    return

            rtstruct_filename = f"RTSTRUCT_original_{os.path.basename(rtstruct_path)}"
            rtstruct_dest = os.path.join(output_dir, rtstruct_filename)
            shutil.copy2(rtstruct_path, rtstruct_dest)

            # ==========================================================
            # 7. CREAR EL "PLAN SOMBRA"
            # ==========================================================
            plan_ds = pydicom.dcmread(original_plan_path)

            new_plan_series_uid = generate_uid()
            new_plan_sop_uid = generate_uid()
            plan_ds.SeriesInstanceUID = new_plan_series_uid
            plan_ds.SOPInstanceUID = new_plan_sop_uid

            if hasattr(plan_ds, 'FractionGroupSequence'):
                for fg in plan_ds.FractionGroupSequence:
                    if 'ReferencedDoseSequence' in fg:
                        del fg.ReferencedDoseSequence
            if 'ReferencedDoseSequence' in plan_ds:
                del plan_ds.ReferencedDoseSequence

            if hasattr(plan_ds, 'ApprovalStatus'):
                plan_ds.ApprovalStatus = "UNAPPROVED"

            if hasattr(plan_ds, 'RTPlanLabel'):
                plan_ds.RTPlanLabel = (str(plan_ds.RTPlanLabel)[:12] + "_EQD2")[:16]
            plan_ds.SeriesDescription = "RadReirradiation_EQD2_ShadowPlan"

            dt = datetime.datetime.now()
            plan_ds.InstanceCreationDate = dt.strftime('%Y%m%d')
            plan_ds.InstanceCreationTime = dt.strftime('%H%M%S')

            plan_filename = f"RTPLAN_EQD2shadow_{dt.strftime('%H%M%S')}.dcm"
            plan_save_path = os.path.join(output_dir, plan_filename)
            pydicom.dcmwrite(plan_save_path, plan_ds)

            # ==========================================================
            # 8. MUTACIÓN CLÍNICA: Aislar el RTDOSE
            # ==========================================================
            ds.SeriesInstanceUID = generate_uid()
            ds.SOPInstanceUID = generate_uid()
            ds.SeriesDescription = "RadReirradiation_EQD2_Sum"

            plan_ref_item.ReferencedSOPClassUID = plan_ds.SOPClassUID
            plan_ref_item.ReferencedSOPInstanceUID = new_plan_sop_uid
            ds.DoseSummationType = "PLAN"

            if hasattr(ds, 'SeriesNumber'):
                ds.SeriesNumber = int(ds.SeriesNumber) + 100
            else:
                ds.SeriesNumber = 999

            ds.InstanceCreationDate = dt.strftime('%Y%m%d')
            ds.InstanceCreationTime = dt.strftime('%H%M%S')
            if hasattr(ds, 'ContentDate'): ds.ContentDate = ds.InstanceCreationDate
            if hasattr(ds, 'ContentTime'): ds.ContentTime = ds.InstanceCreationTime

            # 9. GUARDAR EL NUEVO ARCHIVO DE DOSIS
            dose_filename = f"RTDOSE_EQD2_{dt.strftime('%H%M%S')}.dcm"
            dose_save_path = os.path.join(output_dir, dose_filename)
            pydicom.dcmwrite(dose_save_path, ds)

            # 10. NOTIFICACIÓN DE ÉXITO
            slicer.util.showStatusMessage(f"Success! Saved at: {output_dir}")
            qt.QMessageBox.information(
                None, "Export Successful",
                f"DICOM files saved in:\n\n{output_dir}\n\n"
                f"1) {rtstruct_filename}  (original Structure Set)\n"
                f"2) {plan_filename}  (shadow RTPLAN)\n"
                f"3) {dose_filename}  (EQD2 RTDOSE)\n\n"
                "Select and import ALL THREE files together into Eclipse."
            )

        except Exception as e:
            import traceback
            slicer.util.errorDisplay(f"An error occurred during export:\n{str(e)}")
            traceback.print_exc()

    def attemptSilentFractionExtraction(self, dose_node, spinbox):
        """Busca silenciosamente el RTPLAN usando UIDs, o como último recurso, coincidencia de nombres en la BD."""
        if not dose_node:
            return

        try:
            import slicer
            import pydicom
            import os

            shNode = slicer.vtkMRMLSubjectHierarchyNode.GetSubjectHierarchyNode(slicer.mrmlScene)
            db = slicer.dicomDatabase

            # =========================================================================
            # 1. RASTREADOR DE ATRIBUTOS (Busca UID de Dosis o UID de Estudio)
            # =========================================================================
            dose_uid = None
            study_uid = None

            def find_attributes_in_hierarchy(node):
                d_uid, s_uid = None, None
                if node.GetAttribute("DICOM.instanceUIDs"):
                    d_uid = node.GetAttribute("DICOM.instanceUIDs").split()[0]

                item = shNode.GetItemByDataNode(node)
                while item:
                    if not d_uid and shNode.GetItemAttribute(item, "DICOM.instanceUIDs"):
                        d_uid = shNode.GetItemAttribute(item, "DICOM.instanceUIDs").split()[0]
                    if not s_uid and shNode.GetItemAttribute(item, "DICOM.StudyInstanceUID"):
                        s_uid = shNode.GetItemAttribute(item, "DICOM.StudyInstanceUID")
                    if d_uid and s_uid: break
                    item = shNode.GetItemParent(item)
                return d_uid, s_uid

            dose_uid, study_uid = find_attributes_in_hierarchy(dose_node)

            if not dose_uid and not study_uid:
                base_name = dose_node.GetName().replace("_Resampled", "").split(": ")[-1]
                for v_node in slicer.util.getNodesByClass("vtkMRMLScalarVolumeNode"):
                    if v_node == dose_node: continue
                    if base_name in v_node.GetName():
                        dose_uid, study_uid = find_attributes_in_hierarchy(v_node)
                        if dose_uid or study_uid: break

            target_plan_path = None
            plan_ref_item = None

            # =========================================================================
            # ESTRATEGIA A: Match Perfecto (UID Directo)
            # =========================================================================
            if dose_uid:
                dose_path = db.fileForInstance(dose_uid)
                if dose_path and os.path.exists(dose_path):
                    ds_dose = pydicom.dcmread(dose_path, stop_before_pixels=True)
                    if hasattr(ds_dose, 'ReferencedRTPlanSequence') and len(ds_dose.ReferencedRTPlanSequence) > 0:
                        plan_ref_item = ds_dose.ReferencedRTPlanSequence[0]
                        target_plan_path = db.fileForInstance(plan_ref_item.ReferencedSOPInstanceUID)

            # =========================================================================
            # ESTRATEGIA B: Match Familiar (Study UID)
            # =========================================================================
            if not target_plan_path and study_uid:
                for s in db.seriesForStudy(study_uid):
                    instances = db.instancesForSeries(s)
                    if instances:
                        temp_path = db.fileForInstance(instances[0])
                        if temp_path and os.path.exists(temp_path):
                            if pydicom.dcmread(temp_path, stop_before_pixels=True).Modality == "RTPLAN":
                                target_plan_path = temp_path
                                break

            # =========================================================================
            # ESTRATEGIA C: El Detective de Nombres (Búsqueda Ciega en DB)
            # =========================================================================
            if not target_plan_path and db.isOpen:
                print(f"DEBUG Ninja: Iniciando búsqueda ciega por nombre para '{dose_node.GetName()}'...")
                # Limpiar el nombre (ej. quitar "36: " y "_Resampled")
                clean_name = dose_node.GetName().replace("_Resampled", "")
                clean_name = clean_name.split(": ")[-1].lower().strip()

                found_study_uid = None

                # 1. Buscar a qué estudio pertenece basándose en el nombre de la Serie de la Dosis
                for patient in db.patients():
                    for study in db.studiesForPatient(patient):
                        for series in db.seriesForStudy(study):
                            instances = db.instancesForSeries(series)
                            if not instances: continue
                            path = db.fileForInstance(instances[0])
                            if path and os.path.exists(path):
                                try:
                                    ds_temp = pydicom.dcmread(path, stop_before_pixels=True)
                                    if ds_temp.Modality == "RTDOSE":
                                        series_desc = str(getattr(ds_temp, 'SeriesDescription', '')).lower()
                                        if clean_name in series_desc or series_desc in clean_name:
                                            found_study_uid = study
                                            print(
                                                f"DEBUG Ninja: Coincidencia de nombre! Dosis pertenece al estudio: {study}")
                                            break
                                except:
                                    pass
                        if found_study_uid: break
                    if found_study_uid: break

                # 2. Si encontramos el estudio, atrapar su RTPLAN
                if found_study_uid:
                    for series in db.seriesForStudy(found_study_uid):
                        instances = db.instancesForSeries(series)
                        if not instances: continue
                        path = db.fileForInstance(instances[0])
                        if path and os.path.exists(path):
                            try:
                                if pydicom.dcmread(path, stop_before_pixels=True).Modality == "RTPLAN":
                                    target_plan_path = path
                                    print(f"DEBUG Ninja: Plan recuperado mediante Estrategia C -> {path}")
                                    break
                            except:
                                pass

            # =========================================================================
            # EXTRACCIÓN DE FRACCIONES
            # =========================================================================
            if not target_plan_path or not os.path.exists(target_plan_path):
                print(
                    f"DEBUG Ninja: Todas las estrategias fallaron. Slicer desconectó totalmente '{dose_node.GetName()}'.")
                return

            ds_plan = pydicom.dcmread(target_plan_path, stop_before_pixels=True)
            if not hasattr(ds_plan, 'FractionGroupSequence') or len(ds_plan.FractionGroupSequence) == 0:
                return

            referenced_fg_numbers = None
            if plan_ref_item and hasattr(plan_ref_item, 'ReferencedFractionGroupSequence'):
                referenced_fg_numbers = {
                    int(fg.ReferencedFractionGroupNumber)
                    for fg in plan_ref_item.ReferencedFractionGroupSequence
                }

            if referenced_fg_numbers:
                relevant_fgs = [fg for fg in ds_plan.FractionGroupSequence
                                if int(getattr(fg, 'FractionGroupNumber', -1)) in referenced_fg_numbers]
            else:
                relevant_fgs = list(ds_plan.FractionGroupSequence)

            total_fractions = sum(
                int(fg.NumberOfFractionsPlanned) for fg in relevant_fgs
                if hasattr(fg, 'NumberOfFractionsPlanned')
            )

            if total_fractions > 0:
                spinbox.setValue(total_fractions)
                print(f"ÉXITO Ninja: {total_fractions} fracciones inyectadas para '{dose_node.GetName()}'.")

        except Exception as e:
                pass  # Silencio absoluto ante errores

    def onExportPdfClicked(self):
        """Collects the data of the analysis and writes the clinical report as a PDF."""
        import datetime

        if not self._ensureReportMetrics():
            return
        now = datetime.datetime.now()
        default_name = f"RadReirradiation_Report_{now.strftime('%Y%m%d_%H%M%S')}.pdf"
        save_path = qt.QFileDialog.getSaveFileName(None, "Save Clinical Report", default_name, "PDF Files (*.pdf)")
        if not save_path:
            return

        slicer.util.showStatusMessage("Generating PDF Report...")
        slicer.app.processEvents()
        try:
            data = self._collectReportData()
            data["date"] = now.strftime("%B %d, %Y - %H:%M:%S")
            _ClinicalReport(data).write(save_path)
        except Exception as e:
            logging.exception("The PDF report could not be generated")
            slicer.util.errorDisplay(f"Failed to generate PDF:\n{str(e)}")
            return
        slicer.util.showStatusMessage("Report successfully saved!")
        qt.QMessageBox.information(None, "Success", f"Clinical report saved successfully at:\n\n{save_path}")

    def _ensureReportMetrics(self):
        """The report always contains the metrics table. If it was not calculated, it is calculated now
        from the same dose as the DVH. Returns False if there is nothing to report."""
        if self.metrics_table.rowCount > 0:
            return True
        if self._blockedByPendingAlignment():
            return False
        dose_node = slicer.mrmlScene.GetNodeByID(self._dvh_report["dose"][0]) if self._dvh_report else None
        if dose_node is not None:
            self._calculateMetrics(dose_node)
        if self.metrics_table.rowCount == 0:
            slicer.util.warningDisplay(
                "There are no metrics to report. Make sure that the structures are visible and click "
                "'Calculate Metrics EQD2'.", windowTitle="Clinical Report")
            return False
        return True

    def _collectReportData(self):
        """Everything that the PDF report shows, as plain Python data."""
        metrics_dose = self._metrics_dose or ("", "N/A")
        setup = self._reportSetup(metrics_dose[0])
        date_rt1, date_rt2, elapsed = self._reportDates()
        patient_name, patient_id = self._reportPatient(self.dose_b_selector.currentNode())
        rtstruct_node = self.rtstruct_selector.currentNode()

        structures = []
        for row in range(self.metrics_table.rowCount):
            name, dmax, dmean = [self.metrics_table.item(row, column).text() for column in range(3)]
            bio = setup["bio_config"].get(name)
            structures.append({
                "name": name,
                "previous": name.endswith("_PREV"),
                "role": bio["role"] if bio else "Unspecified",
                "alpha_beta": f"{bio['alpha_beta']:.1f}" if bio else "3.0 (default)",
                "recovery": f"{bio['recovery_percent']} %" if bio else "0 % (default)",
                "dmax": dmax,
                "dmean": dmean,
            })

        return {
            "patient_name": patient_name,
            "patient_id": patient_id,
            "date_rt1": date_rt1,
            "date_rt2": date_rt2,
            "elapsed": elapsed,
            "rtstruct": rtstruct_node.GetName() if rtstruct_node else "N/A",
            "registration": self._reportRegistration(setup),
            "setup": setup,
            "metrics_dose": metrics_dose[1],
            # The volume used for the table, which may differ from the current value of the control
            "dmax_title": self.metrics_table.horizontalHeaderItem(1).text(),
            "structures": structures,
            "dvh": self._reportDvh(metrics_dose[0]),
        }

    def _reportSetup(self, metrics_dose_id):
        """Settings used to calculate the EQD2, or the current ones if the dose was not calculated in this session."""
        if self._eqd2_setup and self._eqd2_setup["eqd2_id"] == metrics_dose_id:
            return self._eqd2_setup

        def name(node):
            return node.GetName() if node else "N/A"

        boost_a = self.boost_a_checkbox.isChecked()
        boost_b = self.boost_b_checkbox.isChecked()
        return {
            "bio_config": self.getBiologicalConfiguration(),
            "registration": self._registration_description,
            "dose_a": name(self.dose_a_selector.currentNode()),
            "dose_b": name(self.dose_b_selector.currentNode()),
            "fx_a": self.fractions_a_spinbox.value,
            "fx_b": self.fractions_b_spinbox.value,
            "boost_a": name(self.moving_boost_dose_selector.currentNode()) if boost_a else None,
            "fx_boost_a": self.fractions_boost_a_spinbox.value,
            "boost_b": name(self.fixed_boost_dose_selector.currentNode()) if boost_b else None,
            "fx_boost_b": self.fractions_boost_b_spinbox.value,
        }

    @staticmethod
    def _reportRegistration(setup):
        if "_Resampled" not in setup["dose_a"] and "_Resampled" not in setup["dose_b"]:
            return "Native DICOM Coordinates"
        return setup["registration"] or "Unspecified method & Resampled"

    def _reportDates(self):
        """Study dates (from the titles of Panel 1) and time between them."""
        import datetime

        dates = []
        for box in (self.rt1_groupBox, self.rt2_groupBox):
            match = re.search(r'Date:\s*(\d{4}-\d{2}-\d{2})', box.title)
            dates.append(match.group(1) if match else "Unknown Date")
        try:
            first, second = [datetime.datetime.strptime(date, "%Y-%m-%d") for date in dates]
        except ValueError:
            return dates[0], dates[1], "N/A"
        days = abs((second - first).days)
        months = days // 30
        return dates[0], dates[1], f"{months} months ({days} days)" if months > 0 else f"{days} days"

    def _reportPatient(self, dose_node):
        name, patient_id = "Unknown Patient", "Unknown ID"
        if dose_node:
            try:
                hierarchy = slicer.vtkMRMLSubjectHierarchyNode.GetSubjectHierarchyNode(slicer.mrmlScene)
                item = hierarchy.GetItemByDataNode(dose_node)
                while item:
                    dicom_name = hierarchy.GetItemAttribute(item, "DICOM.PatientName")
                    dicom_id = hierarchy.GetItemAttribute(item, "DICOM.PatientID")
                    if dicom_name or dicom_id:
                        name = dicom_name.replace('^', ' ').strip() if dicom_name else name
                        patient_id = dicom_id.strip() if dicom_id else patient_id
                        break
                    item = hierarchy.GetItemParent(item)
            except Exception as e:
                logging.warning(f"Could not read the patient data for the report: {e}")
        return name, patient_id

    def _reportDvh(self, metrics_dose_id):
        """DVH with the zoom that the user sees, or None if Show DVH was not used for the current results."""
        chart_node = getattr(self, '_dvh_chart_node', None)
        if self._dvh_report is None or chart_node is None or not slicer.mrmlScene.IsNodePresent(chart_node):
            return None
        return {
            "dose": self._dvh_report["dose"][1],
            "same_dose": self._dvh_report["dose"][0] == metrics_dose_id,
            "y_title": self._dvh_report["y_title"],
            "curves": self._dvh_report["curves"],
            "x_range": tuple(chart_node.GetXAxisRange()),
            "y_range": tuple(chart_node.GetYAxisRange()),
        }


# ==========================================================
# 3. LÓGICA MATEMÁTICA (CEREBRO)
# ==========================================================

class RadReirradiationLogic(ScriptedLoadableModuleLogic):
    def __init__(self):
        ScriptedLoadableModuleLogic.__init__(self)
        # Quality indicators of the last automatic registration
        self.last_registration_stats = None

    # ==========================================================
    # FAST LOAD
    # ==========================================================
    STRUCT_UID_ATTRIBUTE = "RadReirradiation.StructureSetUID"
    ROI_NUMBER_TAG = "DicomRtImport.RoiNumber"  # Segment tag written by SlicerRT

    # Structures that are rarely analyzed but expensive to load. They are only unchecked by default.
    _BULKY_ROI_TYPES = {"EXTERNAL", "SUPPORT", "DOSE_REGION", "CONTROL", "ISOCENTER", "MARKER", "REGISTRATION",
                        "FIXATION"}
    _BULKY_ROI_NAMES = re.compile(
        r"^(couch|table)|^(body|external|skin|piel|cuerpo|contorno|mesa)([\W_\d].*)?$"
        r"|(^|[\W_])(couch|ring|rings|anillo|anillos)([\W_\d]|$)", re.IGNORECASE)

    @classmethod
    def isBulkyStructure(cls, name, roi_type=""):
        return (roi_type or "").upper() in cls._BULKY_ROI_TYPES or bool(cls._BULKY_ROI_NAMES.search(name.strip()))

    @classmethod
    def readRoiList(cls, path):
        """Returns the ROIs of an RTSTRUCT (number, name, bulky) without decoding the contours."""
        import pydicom
        ds = pydicom.dcmread(path, force=True, specific_tags=["StructureSetROISequence", "RTROIObservationsSequence"])
        types = {}
        for observation in ds.get("RTROIObservationsSequence") or []:
            if "ReferencedROINumber" in observation:
                types[int(observation.ReferencedROINumber)] = str(observation.get("RTROIInterpretedType") or "")
        rois = []
        for roi in ds.get("StructureSetROISequence") or []:
            number = int(roi.ROINumber)
            name = str(roi.get("ROIName") or f"ROI {number}")
            rois.append({"number": number, "name": name, "bulky": cls.isBulkyStructure(name, types.get(number, ""))})
        return rois

    @staticmethod
    def referencedCtSeriesUid(path):
        """Series UID of the image on which an RTSTRUCT was contoured ('' if not specified)."""
        import pydicom
        ds = pydicom.dcmread(path, force=True, specific_tags=["ReferencedFrameOfReferenceSequence"])
        for frame in ds.get("ReferencedFrameOfReferenceSequence") or []:
            for study in frame.get("RTReferencedStudySequence") or []:
                for series in study.get("RTReferencedSeriesSequence") or []:
                    if series.get("SeriesInstanceUID"):
                        return str(series.SeriesInstanceUID)
        return ""

    @staticmethod
    def writeFilteredStructureSet(source_path, target_path, roi_numbers, new_uids=False):
        """Writes a copy of an RTSTRUCT that contains only the given ROIs. Contour points are copied unchanged.
        The source file is never modified."""
        import pydicom
        from pydicom.uid import generate_uid
        keep = {int(n) for n in roi_numbers}
        ds = pydicom.dcmread(source_path, force=True)
        for keyword, number_keyword in (("StructureSetROISequence", "ROINumber"),
                                        ("ROIContourSequence", "ReferencedROINumber"),
                                        ("RTROIObservationsSequence", "ReferencedROINumber")):
            if keyword in ds:
                items = [item for item in getattr(ds, keyword)
                         if number_keyword in item and int(getattr(item, number_keyword)) in keep]
                setattr(ds, keyword, pydicom.sequence.Sequence(items))
        if new_uids:
            # Prevents a clash in the subject hierarchy with the structure set that is already loaded
            ds.SeriesInstanceUID = generate_uid()
            ds.SOPInstanceUID = generate_uid()
            if getattr(ds, "file_meta", None) and "MediaStorageSOPInstanceUID" in ds.file_meta:
                ds.file_meta.MediaStorageSOPInstanceUID = ds.SOPInstanceUID
        ds.save_as(target_path)

    def loadCtSeries(self, files):
        plugin = slicer.modules.dicomPlugins["DICOMScalarVolumePlugin"]()
        loadables = plugin.examineForImport([list(files)])
        if not loadables:
            raise RuntimeError("The CT series could not be read.")
        node = plugin.load(max(loadables, key=lambda l: (l.confidence, bool(l.selected))))
        if not node:
            raise RuntimeError("The CT series could not be loaded.")
        return node

    def loadRtFile(self, path, node_class):
        """Loads one RT file through SlicerRT and returns the new node of the given class."""
        previous = {n.GetID() for n in slicer.util.getNodesByClass(node_class)}
        plugin = slicer.modules.dicomPlugins["DicomRtImportExportPlugin"]()
        loadables = plugin.examineForImport([[path]])
        if not loadables or not plugin.load(loadables[0]):
            raise RuntimeError(f"SlicerRT could not load the file {os.path.basename(path)}.")
        new_nodes = [n for n in slicer.util.getNodesByClass(node_class) if n.GetID() not in previous]
        return new_nodes[-1] if new_nodes else None

    def loadedRoiNumbers(self, segmentation_node):
        numbers = set()
        segmentation = segmentation_node.GetSegmentation()
        for i in range(segmentation.GetNumberOfSegments()):
            tag = vtk.reference("")
            if segmentation.GetNthSegment(i).GetTag(self.ROI_NUMBER_TAG, tag):
                numbers.add(int(tag.get()))
        return numbers

    def loadStructures(self, path, roi_numbers, new_uids=False):
        """Loads only the given ROIs. SlicerRT builds the surfaces exactly as in a normal load.
        Returns (segmentation node, names of the ROIs that produced no segment)."""
        import shutil
        import tempfile
        names = {r["number"]: r["name"] for r in self.readRoiList(path)}
        temp_dir = tempfile.mkdtemp(prefix="RadReirradiation_")
        try:
            temp_path = os.path.join(temp_dir, "RS.dcm")
            self.writeFilteredStructureSet(path, temp_path, roi_numbers, new_uids)
            node = self.loadRtFile(temp_path, "vtkMRMLSegmentationNode")
        finally:
            shutil.rmtree(temp_dir, ignore_errors=True)
        if node is None:
            raise RuntimeError("None of the selected structures contains contours.")
        loaded = self.loadedRoiNumbers(node)
        return node, [names.get(n, str(n)) for n in roi_numbers if n not in loaded]

    def addStructures(self, target_node, path, roi_numbers):
        """Loads more ROIs of the same RTSTRUCT into a segmentation that is already in the scene."""
        temp_node, missing = self.loadStructures(path, roi_numbers, new_uids=True)
        try:
            source = temp_node.GetSegmentation()
            target = target_node.GetSegmentation()
            registered = target_node.GetName().endswith("_REGISTERED")
            for i in range(source.GetNumberOfSegments()):
                segment = slicer.vtkSegment()
                segment.DeepCopy(source.GetNthSegment(i))
                if registered:
                    # Same naming used by the registration step for the structures of RT1
                    segment.SetName(segment.GetName() + "_PREV")
                if not target.AddSegment(segment, target.GenerateUniqueSegmentID("Segment")):
                    raise RuntimeError(f"Structure {segment.GetName()} could not be added.")
        finally:
            if temp_node.GetDisplayNode():
                slicer.mrmlScene.RemoveNode(temp_node.GetDisplayNode())
            slicer.mrmlScene.RemoveNode(temp_node)
        return missing

    def listPatients(self):
        """Returns [(patient key, display name)] from the DICOM database."""
        db = slicer.dicomDatabase
        patients = []
        for patient in db.patients():
            file = next((f for study in db.studiesForPatient(patient) for series in db.seriesForStudy(study)
                         for f in db.filesForSeries(series)[:1]), None)
            if file:
                name = db.fileValue(file, "0010,0010").replace("^", " ").strip() or "No name"
                patients.append((patient, f"{name} ({db.fileValue(file, '0010,0020')})"))
        return sorted(patients, key=lambda p: p[1].lower())

    def listStudies(self, patient):
        """Returns the studies of a patient sorted by date, with their CT, RTSTRUCT and RTDOSE objects."""
        db = slicer.dicomDatabase
        studies = []
        for study_uid in db.studiesForPatient(patient):
            study = {"date": "", "description": "", "CT": [], "RS": [], "DOSE": []}
            for series_uid in db.seriesForStudy(study_uid):
                files = [f for f in db.filesForSeries(series_uid) if f]
                if not files:
                    continue
                study["date"] = study["date"] or db.fileValue(files[0], "0008,0020")
                study["description"] = study["description"] or db.fileValue(files[0], "0008,1030")
                modality = db.fileValue(files[0], "0008,0060")
                description = db.fileValue(files[0], "0008,103E") or "No description"
                if modality == "CT":
                    study["CT"].append({"uid": series_uid, "files": files, "frame": db.fileValue(files[0], "0020,0052"),
                                        "label": f"{description} ({len(files)} images)"})
                elif modality in ("RTSTRUCT", "RTDOSE"):
                    # A series can contain several RT objects, each one in its own file
                    for file in files:
                        item = {"file": file, "uid": db.fileValue(file, "0008,0018"),
                                "frame": db.fileValue(file, "0020,0052")}
                        if modality == "RTSTRUCT":
                            item["label"] = db.fileValue(file, "3006,0002") or description
                            study["RS"].append(item)
                        else:
                            item["label"] = self._doseLabel(file, description)
                            study["DOSE"].append(item)
            if study["CT"] or study["RS"] or study["DOSE"]:
                studies.append(study)
        return sorted(studies, key=lambda s: s["date"])

    @staticmethod
    def _doseLabel(path, description):
        """Dose description with plan label and summation type, so that similar doses can be told apart."""
        import pydicom
        parts = [description]
        try:
            ds = pydicom.dcmread(path, force=True, stop_before_pixels=True)
            plans = ds.get("ReferencedRTPlanSequence") or []
            plan_path = slicer.dicomDatabase.fileForInstance(str(plans[0].ReferencedSOPInstanceUID)) if plans else ""
            if plan_path:
                parts.append(f"Plan: {slicer.dicomDatabase.fileValue(plan_path, '300A,0002')}")
            if ds.get("DoseSummationType"):
                parts.append(str(ds.DoseSummationType))
        except Exception as e:
            logging.warning(f"Could not read the dose header: {e}")
        return " | ".join(parts)

    def runFastRegistration(self, fixed_ct, moving_ct, moving_dose, fixed_dose, use_deformable=False, use_affine=False,
                            manual_transform=None, use_manual_only=False, moving_boost_dose=None,
                            roi_bounds=None, quality="standard", manually_adjusted=False):
        # ==========================================================
        # UX: INICIAR VENTANA DE CARGA Y CURSOR DE ESPERA
        # ==========================================================
        slicer.app.setOverrideCursor(qt.Qt.WaitCursor)
        progress = slicer.util.createProgressDialog(
            parent=slicer.util.mainWindow(),
            labelText="Preparing the registration...",
            windowTitle="RadReirradiation Processing",
            value=0, maximum=0 if use_manual_only else 100
        )
        progress.setWindowModality(qt.Qt.ApplicationModal)
        progress.setAutoClose(False)
        progress.setAutoReset(False)
        if use_manual_only:
            progress.setCancelButton(None)
        progress.show()
        slicer.app.processEvents()

        try:
            # ==========================================================
            # 1 AL 6: EJECUTAR MOTOR DE REGISTRO (RadReirradiationLib)
            # ==========================================================
            final_transform = None
            is_manual_active = (manual_transform is not None) and (
                        moving_ct.GetParentTransformNode() == manual_transform)

            self.last_registration_stats = None
            if not use_manual_only:
                final_transform = self._registerCts(fixed_ct, moving_ct, manual_transform if is_manual_active else None,
                                                    manually_adjusted, roi_bounds, use_affine, use_deformable, quality,
                                                    progress)
                if not final_transform:
                    return None, None, None  # Cancelled by the user
                progress.setLabelText("Resampling the dose...")
                slicer.app.processEvents()

            # ==========================================================
            # 7. MOVER LA DOSIS BASE (BRAINSResample)
            # ==========================================================
            if moving_boost_dose:
                output_dose_name = f"{moving_dose.GetName()}_With_Boost_Resampled"
            else:
                output_dose_name = f"{moving_dose.GetName()}_Resampled"

            volumesLogic = slicer.modules.volumes.logic()
            reference_volume = fixed_dose if fixed_dose else fixed_ct

            outputDose = volumesLogic.CloneVolume(slicer.mrmlScene, reference_volume, output_dose_name)
            outputDose.SetAttribute("DICOM.Modality", "RTDOSE")

            resample_params = {
                "inputVolume": moving_dose.GetID(),
                "referenceVolume": reference_volume.GetID(),
                "outputVolume": outputDose.GetID(),
                "interpolationMode": "Linear",
                "pixelType": "float"
            }

            if not use_manual_only and final_transform:
                resample_params["warpTransform"] = final_transform.GetID()
            elif use_manual_only and is_manual_active:
                resample_params["warpTransform"] = manual_transform.GetID()

            cliNodeResample = slicer.cli.runSync(slicer.modules.brainsresample, None, resample_params)
            if cliNodeResample.GetStatus() & cliNodeResample.ErrorsMask:
                raise ValueError("The Dose resample (BRAINSResample) failed.")

            # ==========================================================
            # 7.5. MOVER LA DOSIS BOOST SI EXISTE (El mismo movimiento)
            # ==========================================================
            outputBoostDose = None
            if moving_boost_dose:
                boost_name = f"{moving_boost_dose.GetName()}_Resampled"
                outputBoostDose = volumesLogic.CloneVolume(slicer.mrmlScene, reference_volume, boost_name)
                outputBoostDose.SetAttribute("DICOM.Modality", "RTDOSE")

                resample_boost_params = {
                    "inputVolume": moving_boost_dose.GetID(),
                    "referenceVolume": reference_volume.GetID(),
                    "outputVolume": outputBoostDose.GetID(),
                    "interpolationMode": "Linear",
                    "pixelType": "float"
                }

                # Aplicamos exactamente la misma matriz de deformación
                if not use_manual_only and final_transform:
                    resample_boost_params["warpTransform"] = final_transform.GetID()
                elif use_manual_only and is_manual_active:
                    resample_boost_params["warpTransform"] = manual_transform.GetID()

                cliNodeBoost = slicer.cli.runSync(slicer.modules.brainsresample, None, resample_boost_params)
                if cliNodeBoost.GetStatus() & cliNodeBoost.ErrorsMask:
                    raise ValueError("The Boost Dose resample failed.")

            # ==========================================================
            # 8. ACTUALIZAR LA PANTALLA
            # ==========================================================
            if not use_manual_only and final_transform:
                moving_ct.SetAndObserveTransformNodeID(final_transform.GetID())

            # Colocamos las imágenes en los visores
            slicer.util.setSliceViewerLayers(background=fixed_ct, foreground=moving_ct, foregroundOpacity=0.5)

            # Forzar a Slicer a centrar la cámara y ajustar el zoom automáticamente
            slicer.util.resetSliceViews()

            # ==========================================================
            # 9. RETORNAR RESULTADOS (Dosis Base, Matriz y Boost)
            # ==========================================================
            applied_transform = final_transform if not use_manual_only else manual_transform

            return outputDose, applied_transform, outputBoostDose

        finally:
            progress.close()
            slicer.app.restoreOverrideCursor()

    # RAS (Slicer) <-> LPS (DICOM, SimpleITK)
    _RAS_LPS = (-1.0, -1.0, 1.0, 1.0)

    @staticmethod
    def _sitkImageFromVolume(node):
        """CT as SimpleITK image in LPS, without the transform applied to the node."""
        import numpy as np
        import SimpleITK as sitk
        matrix = vtk.vtkMatrix4x4()
        node.GetIJKToRASMatrix(matrix)
        ijk_to_lps = np.diag(RadReirradiationLogic._RAS_LPS) @ slicer.util.arrayFromVTKMatrix(matrix)
        spacing = np.linalg.norm(ijk_to_lps[:3, :3], axis=0)
        image = sitk.GetImageFromArray(slicer.util.arrayFromVolume(node))
        image.SetSpacing(spacing.tolist())
        image.SetOrigin(ijk_to_lps[:3, 3].tolist())
        image.SetDirection((ijk_to_lps[:3, :3] / spacing).ravel().tolist())
        return image

    def defaultRoiBounds(self, fixed_ct):
        """Initial box of the region of interest, as RAS bounds."""
        from RadReirradiationLib import registration
        low, high = registration.defaultRoi(self._sitkImageFromVolume(fixed_ct))
        return [-high[0], -low[0], -high[1], -low[1], low[2], high[2]]

    def _registerCts(self, fixed_ct, moving_ct, manual_transform, manually_adjusted, roi_bounds, use_affine,
                     use_deformable, quality, progress):
        """Automatic registration. Returns the transform node (moving to fixed), or None if the user cancelled."""
        import numpy as np
        from RadReirradiationLib import registration
        flip = np.diag(self._RAS_LPS)

        start = None
        if manual_transform:
            matrix = vtk.vtkMatrix4x4()
            manual_transform.GetMatrixTransformFromParent(matrix)
            start = flip @ slicer.util.arrayFromVTKMatrix(matrix) @ flip

        roi = None
        if roi_bounds:
            # Left-right and antero-posterior axes are opposite in RAS and LPS
            r = roi_bounds
            roi = ([-r[1], -r[3], r[4]], [-r[0], -r[2], r[5]])

        def onProgress(percent, message):
            progress.setValue(percent)
            progress.setLabelText(message)
            slicer.app.processEvents()
            return not progress.wasCanceled

        try:
            result = registration.register(
                self._sitkImageFromVolume(fixed_ct), self._sitkImageFromVolume(moving_ct), start=start,
                search=not (manual_transform and manually_adjusted), roi=roi, affine=use_affine,
                deformable=use_deformable, quality=quality, progress=onProgress)
        except registration.RegistrationCancelled:
            return None
        self.last_registration_stats = result.stats
        logging.info(f"RadReirradiation registration: {result.stats}")

        node = slicer.mrmlScene.AddNewNodeByClass("vtkMRMLTransformNode",
                                                  f"Transform_{moving_ct.GetName()}_to_{fixed_ct.GetName()}")
        linear = slicer.util.vtkMatrixFromArray(flip @ result.linear @ flip)
        if result.field is None:
            node.SetMatrixTransformFromParent(linear)
        else:
            transform = vtk.vtkGeneralTransform()
            transform.PostMultiply()
            transform.Concatenate(self._gridTransformFromField(result.field))
            transform.Concatenate(linear)
            node.SetAndObserveTransformFromParent(transform)
        return node

    @staticmethod
    def _gridTransformFromField(field):
        """Displacement field of SimpleITK (LPS) as grid transform of Slicer (RAS)."""
        import numpy as np
        import SimpleITK as sitk
        from vtk.util import numpy_support
        vectors = sitk.GetArrayFromImage(field) * np.array([-1.0, -1.0, 1.0])
        grid = vtk.vtkImageData()
        grid.SetDimensions(field.GetSize())
        grid.SetSpacing(field.GetSpacing())
        origin = field.GetOrigin()
        grid.SetOrigin(-origin[0], -origin[1], origin[2])
        scalars = numpy_support.numpy_to_vtk(vectors.reshape(-1, 3), deep=True, array_type=vtk.VTK_DOUBLE)
        grid.GetPointData().SetScalars(scalars)
        direction = vtk.vtkMatrix4x4()
        direction.SetElement(0, 0, -1.0)
        direction.SetElement(1, 1, -1.0)
        transform = slicer.vtkOrientedGridTransform()
        transform.SetDisplacementGridData(grid)
        transform.SetGridDirectionMatrix(direction)
        transform.SetInterpolationModeToLinear()
        return transform

    @staticmethod
    def registrationDescription(manual_only, affine, deformable, roi):
        """Text of the PDF report."""
        if manual_only:
            return "Manual Alignment & Resampled"
        method = "Deformable" if deformable else "Affine" if affine else "Rigid"
        return f"Auto-Registration ({method}{', limited to ROI' if roi else ''}) & Resampled"

    def registrationSummary(self):
        """Indicators of the last automatic registration, to guide the visual check."""
        stats = self.last_registration_stats
        if not stats:
            return ""
        lines = [f"CT similarity in the registered region (0 to 1): {stats['final_similarity']:.2f}"]
        if "max_displacement" in stats:
            lines[0] += f" (rigid only: {stats['linear_similarity']:.2f})"
            lines.append(f"Local deformation: mean {stats['mean_displacement']:.1f} mm, "
                         f"maximum {stats['max_displacement']:.1f} mm")
            lines.append(f"Local volume change (Jacobian): {stats['min_jacobian']:.2f} to {stats['max_jacobian']:.2f}")
        lines.append(f"Time: {stats['seconds']:.0f} s")
        return "\n".join(lines) + "\n\nThese values do not replace the visual check of the fusion.\n\n"

    def _getSegmentAndNode(self, structure_name):
        """Busca en todos los RTSTRUCTs de la escena la estructura por su nombre."""
        segmentation_nodes = list(slicer.util.getNodesByClass("vtkMRMLSegmentationNode"))
        for node in segmentation_nodes:
            segmentation = node.GetSegmentation()
            segment_id = segmentation.GetSegmentIdBySegmentName(structure_name)
            if segment_id:
                return node, segment_id
        return None, None

    # Marks the volumes that can be used as dose in the calculation
    DOSE_INPUT_ATTRIBUTE = "RadReirradiationDoseInput"

    @staticmethod
    def haveSameGeometry(node_a, node_b, tolerance_mm=0.1):
        """True if every voxel of both volumes is at the same position (compares the corners of the grid)."""
        import numpy as np
        dimensions = node_a.GetImageData().GetDimensions()
        if dimensions != node_b.GetImageData().GetDimensions():
            return False
        corners = np.array([[i, j, k, 1.0] for i in (0, dimensions[0] - 1) for j in (0, dimensions[1] - 1)
                            for k in (0, dimensions[2] - 1)])
        positions = []
        for node in (node_a, node_b):
            matrix = vtk.vtkMatrix4x4()
            node.GetIJKToRASMatrix(matrix)
            ijk_to_ras = np.array([[matrix.GetElement(r, c) for c in range(4)] for r in range(4)])
            positions.append(corners @ ijk_to_ras.T)
        return bool(np.abs(positions[0] - positions[1]).max() <= tolerance_mm)

    def procesarDosis(self, dose_a_node, dose_b_node, fx_a, fx_b, bio_config, custom_name="", boost_a_node=None,
                      fx_boost_a=0, boost_b_node=None, fx_boost_b=0):
        import numpy as np
        import vtk
        import slicer

        # --- PASO A: Validaciones Clínicas ---
        if not dose_a_node or not dose_b_node:
            raise ValueError("Please select both dose matrices (RT1 and RT2) in Panel 2.\n"
                             "They are assigned automatically after the registration.")
        if dose_a_node == dose_b_node:
            raise ValueError("RT1 and RT2 are using the same dose volume. Check the doses in Panel 2.")
        for label, node in (("RT1", dose_a_node), ("RT2", dose_b_node)):
            if not node.GetAttribute(self.DOSE_INPUT_ATTRIBUTE):
                raise ValueError(f"The volume selected for {label} is not a dose: {node.GetName()}")
        if fx_a <= 0 or fx_b <= 0:
            raise ValueError("The number of fractions must be greater than zero.")
        if (boost_a_node and fx_boost_a <= 0) or (boost_b_node and fx_boost_b <= 0):
            raise ValueError("The number of boost fractions must be greater than zero.")
        if not bio_config:
            raise ValueError("Biological configuration is empty. Please generate the table in Panel 3.1.")

        # --- PASO B: Extracción de Vóxeles Base ---
        array_a = slicer.util.arrayFromVolume(dose_a_node)
        array_b = slicer.util.arrayFromVolume(dose_b_node)

        if array_a.shape != array_b.shape:
            raise ValueError(
                f"The Matrix dimensions do not match.\nDose RT1: {array_a.shape}\nDose RT2: {array_b.shape}\nYou must register and resample the images beforehand.")
        if not self.haveSameGeometry(dose_a_node, dose_b_node):
            # The sum is done voxel by voxel: with different grids it would add doses of different points
            raise ValueError("The dose grids of RT1 and RT2 have the same size but not the same position or spacing.\n"
                             "You must register and resample the images beforehand.")

        # ==========================================================
        # Capturar el fondo actual (El CT) antes de que Slicer lo cambie
        # ==========================================================
        fondo_original = None
        layoutManager = slicer.app.layoutManager()
        if layoutManager:
            red_logic = layoutManager.sliceWidget("Red").sliceLogic()
            if red_logic.GetBackgroundLayer():
                fondo_original = red_logic.GetBackgroundLayer().GetVolumeNode()

        # ==========================================================
        # FASE 1: CREACIÓN DE LOS MAPAS BIOLÓGICOS (Lienzos)
        # ==========================================================
        slicer.util.showStatusMessage("Building 3D Biological Maps...")
        slicer.app.processEvents()

        # Usamos -1.0 como marcador temporal para identificar "tejido no clasificado"
        alpha_beta_map = np.full(array_a.shape, -1.0, dtype=np.float32)
        recovery_map = np.full(array_a.shape, -1.0, dtype=np.float32)

        # ==========================================================
        # FASE 2: PINTADO DE MÁSCARAS Y RESOLUCIÓN DE CONFLICTOS
        # ==========================================================
        # Ordenamos las estructuras: Prioridad 'OAR' (0) se pinta primero, 'Tumor' (1) se pinta encima
        sorted_structures = sorted(bio_config.items(), key=lambda item: 0 if item[1]["priority"] == "OAR" else 1)

        for structure_name, config in sorted_structures:
            ab_val = config["alpha_beta"]
            rec_percent = config["recovery_percent"] / 100.0
            priority = config["priority"]

            seg_node, segment_id = self._getSegmentAndNode(structure_name)

            if seg_node and segment_id:
                # Creamos un lienzo en blanco exclusivo para ESTA estructura
                temp_labelmap = slicer.mrmlScene.AddNewNodeByClass("vtkMRMLLabelMapVolumeNode",
                                                                   f"Temp_Bio_Mask_{structure_name}")

                # Proyección geométrica
                segment_ids_array = vtk.vtkStringArray()
                segment_ids_array.InsertNextValue(segment_id)
                slicer.modules.segmentations.logic().ExportSegmentsToLabelmapNode(seg_node, segment_ids_array,
                                                                                  temp_labelmap, dose_a_node)

                # Máscara booleana aislada y exacta del órgano actual
                mask = slicer.util.arrayFromVolume(temp_labelmap) > 0

                if priority == "OAR":
                    # Escenario A: El vóxel está "virgen" (-1.0). Lo pintamos directamente.
                    blank_mask = mask & (alpha_beta_map == -1.0)
                    alpha_beta_map[blank_mask] = ab_val
                    recovery_map[blank_mask] = rec_percent

                    # Escenario B: Solapamiento real con otro órgano ya pintado.
                    overlap_mask = mask & (alpha_beta_map != -1.0)
                    if np.any(overlap_mask):
                        lower_ab_mask = overlap_mask & (ab_val < alpha_beta_map)
                        alpha_beta_map[lower_ab_mask] = ab_val
                        recovery_map[lower_ab_mask] = rec_percent
                else:
                    # Lógica para Tumores: Sobreescriben su área exacta sin afectar al resto
                    alpha_beta_map[mask] = ab_val
                    recovery_map[mask] = rec_percent

                # Destruimos el lienzo inmediatamente para no contaminar la siguiente iteración
                slicer.mrmlScene.RemoveNode(temp_labelmap)

        # Llenado final de seguridad: Todo el tejido de fondo asume los valores estándar de tejido sano
        unclassified_mask = (alpha_beta_map == -1.0)
        alpha_beta_map[unclassified_mask] = 3.0
        recovery_map[unclassified_mask] = 0.0

        # ==========================================================
        # FASE 3: MATEMÁTICA RADIOBIOLÓGICA CON BOOST SECUENCIAL
        # ==========================================================
        slicer.util.showStatusMessage("Calculating Voxel-Based EQD2 with Boost Support...")
        slicer.app.processEvents()

        # Función interna para remuestrear el Boost al tamaño exacto del plan Base
        def resample_boost_to_base(boost_node, base_node, name):
            resampled_node = slicer.mrmlScene.AddNewNodeByClass("vtkMRMLScalarVolumeNode", name)
            params = {
                "inputVolume": boost_node.GetID(),
                "referenceVolume": base_node.GetID(),
                "outputVolume": resampled_node.GetID(),
                "interpolationMode": "Linear",  # Interpolación lineal para dosis
                "pixelType": "float"
            }
            # Ejecutamos el módulo en modo sincrónico (espera a que termine)
            slicer.cli.runSync(slicer.modules.brainsresample, None, params)
            return resampled_node

        # Protegemos contra divisiones por cero
        alpha_beta_map = np.clip(alpha_beta_map, 0.1, 30.0)

        # --- 1. HISTORIA: RT1 (Base + Boost) ---
        d_a_base = array_a / fx_a
        bed_a_total = array_a * (1.0 + (d_a_base / alpha_beta_map))

        if boost_a_node and fx_boost_a > 0:
            slicer.util.showStatusMessage("Resampling RT1 Boost grid to match RT1 Base...")
            slicer.app.processEvents()

            temp_boost_a = resample_boost_to_base(boost_a_node, dose_a_node, "Temp_Boost_A")
            array_boost_a = slicer.util.arrayFromVolume(temp_boost_a)

            d_a_boost = array_boost_a / fx_boost_a
            bed_boost_a = array_boost_a * (1.0 + (d_a_boost / alpha_beta_map))
            bed_a_total = bed_a_total + bed_boost_a

            # Limpieza de memoria
            slicer.mrmlScene.RemoveNode(temp_boost_a)

        # Calculamos el BED efectivo restando la recuperación vóxel a vóxel
        effective_bed_a = bed_a_total * (1.0 - recovery_map)

        # --- 2. PRESENTE: RT2 (Base + Boost) ---
        d_b_base = array_b / fx_b
        bed_b_total = array_b * (1.0 + (d_b_base / alpha_beta_map))

        if boost_b_node and fx_boost_b > 0:
            slicer.util.showStatusMessage("Resampling RT2 Boost grid to match RT2 Base...")
            slicer.app.processEvents()

            temp_boost_b = resample_boost_to_base(boost_b_node, dose_b_node, "Temp_Boost_B")
            array_boost_b = slicer.util.arrayFromVolume(temp_boost_b)

            d_b_boost = array_boost_b / fx_boost_b
            bed_boost_b = array_boost_b * (1.0 + (d_b_boost / alpha_beta_map))
            bed_b_total = bed_b_total + bed_boost_b

            # Limpieza de memoria
            slicer.mrmlScene.RemoveNode(temp_boost_b)

        # --- 3. CONSOLIDACIÓN FINAL ---
        bed_total = effective_bed_a + bed_b_total

        # Convertimos de BED consolidado a EQD2
        eqd2_total = bed_total * (alpha_beta_map / (2.0 + alpha_beta_map))

        # --- PASO D: Retorno a Slicer ---
        slicer.util.showStatusMessage("Rendering clinical volumes...")
        slicer.app.processEvents()

        volumesLogic = slicer.modules.volumes.logic()

        if custom_name:
            nuevo_nombre = custom_name
        else:
            nuevo_nombre = "RadReirradiation_EQD2_VoxelBased"

        eqd2_node = volumesLogic.CloneVolume(slicer.mrmlScene, dose_a_node, nuevo_nombre)
        eqd2_node.SetAttribute("DICOM.Modality", "RTDOSE")
        slicer.util.updateVolumeFromArray(eqd2_node, eqd2_total)

        # ==========================================================
        # --- PASO E: AUTOMATIZACIÓN VISUAL (RECORTE CLÍNICO) ---
        # ==========================================================
        umbral_minimo, dosis_maxima_visual = self.calcularRangoColorwashAuto(eqd2_node)
        self.aplicarColorwash(eqd2_node, umbral_minimo, dosis_maxima_visual, hide_above=False)

        # ==========================================================
        # CORRECCIÓN DE CAPAS: Restaurar el CT original al fondo
        # ==========================================================
        if fondo_original:
            # Colocamos explícitamente el CT original en el fondo y el EQD2 al frente
            slicer.util.setSliceViewerLayers(background=fondo_original, foreground=eqd2_node, foregroundOpacity=0.4)
        else:
            # Respaldo por si no había nada de fondo
            slicer.util.setSliceViewerLayers(foreground=eqd2_node, foregroundOpacity=0.4)

        try:
            color_legend = slicer.modules.colors.logic().AddDefaultColorLegendDisplayNode(eqd2_node)
            color_legend.SetTitleText("Dose EQD2 (Gy)")
            # Leyenda más discreta: Slicer ajusta la letra al tamaño de la barra,
            # así que se reduce la leyenda al 70% del tamaño estándar (0.15 x 0.5 de la vista)
            color_legend.SetSize(0.15 * 0.7, 0.5 * 0.7)
        except Exception as e:
            pass

        slicer.util.showStatusMessage("EQD2 Voxel-Based calculation completed successfully!")
        return eqd2_node

    # ==========================================================
    # COLORWASH DE DOSIS (ESTILO ECLIPSE)
    # ==========================================================
    def calcularRangoColorwashAuto(self, dose_node):
        """Rango automático: 2 Gy hasta el percentil 99.5 x 1.1 (sin superar la dosis máxima)."""
        import numpy as np
        dosis = slicer.util.arrayFromVolume(dose_node)
        dosis_absoluta_max = float(np.max(dosis))
        voxeles_con_dosis = dosis[dosis > 1.0]
        if len(voxeles_con_dosis) > 0:
            dosis_maxima_visual = min(float(np.percentile(voxeles_con_dosis, 99.5)) * 1.1, dosis_absoluta_max)
        else:
            dosis_maxima_visual = dosis_absoluta_max
        umbral_minimo = min(2.0, dosis_maxima_visual * 0.5)
        return umbral_minimo, dosis_maxima_visual

    def _getEclipseColorNode(self):
        color_name = "Eclipse_Dose_Wash"
        color_node = slicer.mrmlScene.GetFirstNodeByName(color_name)
        if not color_node:
            color_node = slicer.mrmlScene.AddNewNodeByClass("vtkMRMLColorTableNode", color_name)
            color_node.SetTypeToUser()
            color_node.SetNumberOfColors(256)

            ctf = vtk.vtkColorTransferFunction()
            ctf.AddRGBPoint(0.00, 0.0, 0.0, 0.6)
            ctf.AddRGBPoint(0.25, 0.0, 0.8, 1.0)
            ctf.AddRGBPoint(0.50, 0.0, 1.0, 0.0)
            ctf.AddRGBPoint(0.75, 1.0, 1.0, 0.0)
            ctf.AddRGBPoint(0.90, 1.0, 0.5, 0.0)
            ctf.AddRGBPoint(1.00, 1.0, 0.0, 0.0)

            for i in range(256):
                r, g, b = ctf.GetColor(i / 255.0)
                color_node.SetColor(i, str(i), r, g, b, 1.0)
        return color_node

    def aplicarColorwash(self, dose_node, dosis_min, dosis_max, hide_above=False):
        """Mapea [dosis_min, dosis_max] a la escala de colores completa.
        Por debajo de dosis_min no se pinta. Por encima de dosis_max se pinta en rojo
        (saturado) o se oculta si hide_above=True (útil en braquiterapia)."""
        import numpy as np
        if dose_node is None:
            return
        display_node = dose_node.GetDisplayNode()
        if display_node is None:
            dose_node.CreateDefaultDisplayNodes()
            display_node = dose_node.GetDisplayNode()

        dosis_min = float(dosis_min)
        dosis_max = float(max(dosis_max, dosis_min + 0.01))
        dosis_absoluta_max = float(np.max(slicer.util.arrayFromVolume(dose_node)))

        display_node.SetAndObserveColorNodeID(self._getEclipseColorNode().GetID())
        display_node.SetAutoWindowLevel(False)
        display_node.SetWindowLevelMinMax(dosis_min, dosis_max)
        display_node.SetAutoThreshold(False)
        display_node.SetApplyThreshold(1)
        display_node.SetLowerThreshold(dosis_min)
        display_node.SetUpperThreshold(dosis_max if hide_above else max(dosis_absoluta_max, dosis_max))


class _StructureChecklist:
    """List of structures with check boxes, name filter and quick selection buttons."""

    def __init__(self):
        self.rois = []
        self.widget = qt.QWidget()
        layout = qt.QVBoxLayout(self.widget)
        layout.setContentsMargins(0, 0, 0, 0)
        self.filter_edit = qt.QLineEdit()
        self.filter_edit.setPlaceholderText("Filter structures...")
        self.filter_edit.connect('textChanged(QString)', self._applyFilter)
        layout.addWidget(self.filter_edit)
        self.list_widget = qt.QListWidget()
        self.list_widget.setMinimumHeight(220)
        layout.addWidget(self.list_widget)
        buttons = qt.QHBoxLayout()
        self._buttons = []
        for text, rule in (("All", lambda roi: True), ("None", lambda roi: False),
                           ("Suggested", lambda roi: not roi["bulky"])):
            button = qt.QPushButton(text)
            button.setAutoDefault(False)
            button.connect('clicked(bool)', lambda checked=False, rule=rule: self._check(rule))
            buttons.addWidget(button)
            self._buttons.append(button)
        layout.addLayout(buttons)

    def setRois(self, rois, check_suggested=True):
        self.rois = list(rois)
        self.filter_edit.setText("")
        self.list_widget.clear()
        for roi in self.rois:
            self.list_widget.addItem(roi["name"])
        self._check(lambda roi: check_suggested and not roi["bulky"])

    def _check(self, rule):
        for row, roi in enumerate(self.rois):
            self.list_widget.item(row).setCheckState(qt.Qt.Checked if rule(roi) else qt.Qt.Unchecked)

    def _applyFilter(self, text):
        for row, roi in enumerate(self.rois):
            self.list_widget.setRowHidden(row, text.lower() not in roi["name"].lower())

    def selectedNumbers(self):
        return [roi["number"] for row, roi in enumerate(self.rois)
                if self.list_widget.item(row).checkState() == qt.Qt.Checked]


def _formatDicomDate(date):
    return f"{date[:4]}-{date[4:6]}-{date[6:]}" if date and len(date) == 8 else (date or "Unknown")


class _TreatmentPanel:
    """Selection of study, CT, RTSTRUCT, structures and doses for one treatment (RT1 or RT2)."""

    def __init__(self, title, logic):
        self.logic = logic
        self.studies = []
        self.cts = []
        self.structs = []
        self.doses = []
        self.reference_ct_uid = ""
        self.group = qt.QGroupBox(title)
        layout = qt.QFormLayout(self.group)
        self.study_combo = self._combo(layout, "Study:", self._onStudyChanged)
        self.struct_combo = self._combo(layout, "RTSTRUCT:", self._onStructChanged)
        self.ct_combo = self._combo(layout, "CT:")
        self.dose_combo = self._combo(layout, "Dose:")
        self.boost_combo = self._combo(layout, "Boost dose:")
        self.checklist = _StructureChecklist()
        layout.addRow(qt.QLabel("Structures to load:"))
        layout.addRow(self.checklist.widget)

    @staticmethod
    def _combo(layout, label, callback=None):
        combo = qt.QComboBox()
        combo.setMinimumContentsLength(28)
        combo.setSizeAdjustPolicy(qt.QComboBox.AdjustToMinimumContentsLengthWithIcon)
        if callback:
            combo.connect('currentIndexChanged(int)', callback)
        layout.addRow(label, combo)
        return combo

    @staticmethod
    def _fill(combo, labels, index):
        combo.blockSignals(True)
        combo.clear()
        for label in labels:
            combo.addItem(label)
        combo.setCurrentIndex(index)
        combo.blockSignals(False)

    def setStudies(self, all_studies, use_newest):
        self.studies = [s for s in all_studies if s["RS"] or s["DOSE"]]
        index = len(self.studies) - 1 if use_newest else min(0, len(self.studies) - 1)
        # The CT can belong to a different study than the plan, so all the CTs of the patient are offered
        self.cts = [dict(ct, label=f"{_formatDicomDate(s['date'])} | {ct['label']}", study=s)
                    for s in all_studies for ct in s["CT"]]
        self._fill(self.ct_combo, ["-- Select --"] + [ct["label"] for ct in self.cts], 0)
        self._fill(self.study_combo,
                   [f"{_formatDicomDate(s['date'])}  {s['description']}" for s in self.studies], index)
        self._onStudyChanged()

    def _onStudyChanged(self, *args):
        index = self.study_combo.currentIndex
        study = self.studies[index] if 0 <= index < len(self.studies) else {"RS": [], "DOSE": []}
        self.structs, self.doses = study["RS"], study["DOSE"]
        self._fill(self.struct_combo, ["None"] + [s["label"] for s in self.structs], len(self.structs))
        # Clinical fail-safe: with several doses the user must choose the base dose
        dose_labels = [d["label"] for d in self.doses]
        self._fill(self.dose_combo, ["-- Select --"] + dose_labels, 1 if len(self.doses) == 1 else 0)
        self._fill(self.boost_combo, ["None"] + dose_labels, 0)
        self._onStructChanged()

    def _onStructChanged(self, *args):
        rs = self._current(self.struct_combo, self.structs)
        rois = []
        self.reference_ct_uid = ""
        if rs:
            try:
                rois = self.logic.readRoiList(rs["file"])
                self.reference_ct_uid = self.logic.referencedCtSeriesUid(rs["file"])
            except Exception as e:
                logging.exception("Could not read the RTSTRUCT")
                slicer.util.warningDisplay(f"The RTSTRUCT could not be read:\n{str(e)}", windowTitle="Fast Load")
        self.checklist.setRois(rois)

        index = self.study_combo.currentIndex
        study = self.studies[index] if 0 <= index < len(self.studies) else None
        same_study = [i for i, ct in enumerate(self.cts) if ct["study"] is study]
        referenced = [i for i, ct in enumerate(self.cts) if ct["uid"] == self.reference_ct_uid]
        if referenced:
            ct_index = referenced[0] + 1
        elif len(same_study) == 1:
            ct_index = same_study[0] + 1
        else:
            ct_index = 0
        self.ct_combo.setCurrentIndex(ct_index)

    @staticmethod
    def _current(combo, items):
        """Selected item, or None for the first entry ('None' / '-- Select --')."""
        index = combo.currentIndex - 1
        return items[index] if 0 <= index < len(items) else None

    def selection(self):
        result = {"CT": self._current(self.ct_combo, self.cts), "RS": None,
                  "DOSE": self._current(self.dose_combo, self.doses),
                  "BOOST": self._current(self.boost_combo, self.doses), "date": "Unknown", "raw_date": ""}
        index = self.study_combo.currentIndex
        if 0 <= index < len(self.studies):
            result["raw_date"] = self.studies[index]["date"]
            result["date"] = _formatDicomDate(result["raw_date"])
        rs = self._current(self.struct_combo, self.structs)
        numbers = self.checklist.selectedNumbers()
        if rs and numbers:
            result["RS"] = dict(rs, rois=numbers)
        return result

    def problems(self, label, selected):
        """Returns (errors, warnings) of the current selection."""
        errors, warnings = [], []
        ct, dose, boost = selected["CT"], selected["DOSE"], selected["BOOST"]
        if not ct:
            errors.append(f"{label}: select a CT.")
        if not dose:
            errors.append(f"{label}: select a dose.")
        if dose and boost and dose["file"] == boost["file"]:
            errors.append(f"{label}: the base dose and the boost dose are the same file.")
        if ct and selected["RS"] and self.reference_ct_uid and ct["uid"] != self.reference_ct_uid:
            warnings.append(f"{label}: the structures were contoured on a different CT.")
        for name, item in (("dose", dose), ("boost dose", boost)):
            if ct and item and ct["frame"] and item["frame"] and ct["frame"] != item["frame"]:
                warnings.append(f"{label}: the {name} and the CT have different frames of reference.")
        return errors, warnings


class _BaseDialog:
    def __init__(self, title, ok_text):
        self.selection = None
        self.dialog = qt.QDialog(slicer.util.mainWindow())
        self.dialog.setWindowTitle(title)
        self.layout = qt.QVBoxLayout(self.dialog)
        self._button_row = qt.QHBoxLayout()
        self.ok_button = qt.QPushButton(ok_text)
        self.ok_button.setDefault(True)
        self.ok_button.connect('clicked(bool)', self._onAccept)
        self.cancel_button = qt.QPushButton("Cancel")
        self.cancel_button.setAutoDefault(False)
        self.cancel_button.connect('clicked(bool)', lambda checked=False: self.dialog.reject())
        self._button_row.addStretch(1)
        self._button_row.addWidget(self.cancel_button)
        self._button_row.addWidget(self.ok_button)

    def exec_(self):
        self.layout.addLayout(self._button_row)
        accepted = bool(self.dialog.exec_())
        self.dialog.deleteLater()
        return accepted


class _FastLoadDialog(_BaseDialog):
    """Chooses, from the DICOM database, what is loaded for RT1 and RT2."""

    def __init__(self, logic):
        _BaseDialog.__init__(self, "Fast Load: Select Data and Structures", "Load")
        self.logic = logic
        self.patients = []

        top = qt.QHBoxLayout()
        top.addWidget(qt.QLabel("Patient:"))
        self.patient_combo = qt.QComboBox()
        self.patient_combo.connect('currentIndexChanged(int)', self._onPatientChanged)
        top.addWidget(self.patient_combo, 1)
        self.import_button = qt.QPushButton("Import DICOM Folder...")
        self.import_button.setAutoDefault(False)
        self.import_button.setToolTip(
            "Adds a folder exported from the TPS to the DICOM database.\n"
            "The files are linked, not copied: keep the folder until the analysis is finished.")
        self.import_button.connect('clicked(bool)', self._onImportClicked)
        top.addWidget(self.import_button)
        self.layout.addLayout(top)

        panels = qt.QHBoxLayout()
        self.prev_panel = _TreatmentPanel("RT1: Previous Treatment (Moving)", logic)
        self.curr_panel = _TreatmentPanel("RT2: Current Plan (Fixed)", logic)
        panels.addWidget(self.prev_panel.group)
        panels.addWidget(self.curr_panel.group)
        self.layout.addLayout(panels)
        hint = qt.QLabel("Large structures such as body, skin, couch and rings are unchecked by default because they "
                         "take the longest to load. Check them only if you need them in the analysis.")
        hint.setWordWrap(True)
        self.layout.addWidget(hint)
        self._refreshPatients()

    def _refreshPatients(self, preferred=None):
        self.patients = self.logic.listPatients()
        keys = [key for key, _ in self.patients]
        _TreatmentPanel._fill(self.patient_combo, [name for _, name in self.patients],
                              keys.index(preferred) if preferred in keys else (0 if keys else -1))
        self._onPatientChanged()

    def _onPatientChanged(self, *args):
        index = self.patient_combo.currentIndex
        studies = []
        qt.QApplication.setOverrideCursor(qt.Qt.WaitCursor)
        try:
            if 0 <= index < len(self.patients):
                studies = self.logic.listStudies(self.patients[index][0])
        except Exception as e:
            logging.exception("Could not read the studies")
            slicer.util.warningDisplay(
                f"The studies of this patient could not be read:\n{str(e)}\n\n"
                "Use the DICOM module and 'Load Data: Manual-match' instead.",
                windowTitle="Fast Load", parent=self.dialog)
        finally:
            qt.QApplication.restoreOverrideCursor()
        # Oldest study as RT1 and newest as RT2
        self.prev_panel.setStudies(studies, use_newest=False)
        self.curr_panel.setStudies(studies, use_newest=True)

    def _onImportClicked(self, *args):
        folder = qt.QFileDialog.getExistingDirectory(self.dialog, "Select the DICOM folder exported from the TPS")
        if not folder:
            return
        from DICOMLib import DICOMUtils
        index = self.patient_combo.currentIndex
        current = self.patients[index][0] if 0 <= index < len(self.patients) else None
        before = {key for key, _ in self.patients}
        qt.QApplication.setOverrideCursor(qt.Qt.WaitCursor)
        try:
            imported = DICOMUtils.importDicom(folder)
        finally:
            qt.QApplication.restoreOverrideCursor()
        if not imported:
            slicer.util.warningDisplay("The folder could not be imported.", windowTitle="Fast Load")
        new = [p for p in slicer.dicomDatabase.patients() if p not in before]
        self._refreshPatients(new[0] if new else current)

    def _onAccept(self, *args):
        prev, curr = self.prev_panel.selection(), self.curr_panel.selection()
        errors, warnings = [], []
        for panel, label, selected in ((self.prev_panel, "RT1", prev), (self.curr_panel, "RT2", curr)):
            panel_errors, panel_warnings = panel.problems(label, selected)
            errors += panel_errors
            warnings += panel_warnings
        if prev["CT"] and curr["CT"] and prev["CT"]["uid"] == curr["CT"]["uid"]:
            errors.append("RT1 and RT2 cannot use the same CT.")
        prev_doses = {d["file"] for d in (prev["DOSE"], prev["BOOST"]) if d}
        curr_doses = {d["file"] for d in (curr["DOSE"], curr["BOOST"]) if d}
        if prev_doses & curr_doses:
            errors.append("The same dose is selected in RT1 and RT2.")
        if prev["RS"] and curr["RS"] and prev["RS"]["file"] == curr["RS"]["file"]:
            errors.append("The same RTSTRUCT is selected in RT1 and RT2.")
        if not prev["RS"] and not curr["RS"]:
            errors.append("Select at least one structure.")
        if errors:
            slicer.util.warningDisplay("\n".join(errors), windowTitle="Check the Selection", parent=self.dialog)
            return
        if prev["raw_date"] and curr["raw_date"] and prev["raw_date"] > curr["raw_date"]:
            warnings.append(f"RT1 (Previous) date {prev['date']} is later than RT2 (Current) date {curr['date']}.")
        if warnings and not slicer.util.confirmYesNoDisplay(
                "\n".join(warnings) + "\n\nContinue anyway?", windowTitle="Check the Selection",
                parent=self.dialog):
            return
        self.selection = {"PREV": prev, "CURR": curr, "patient": self.patients[self.patient_combo.currentIndex][1]}
        self.dialog.accept()


class _AddStructuresDialog(_BaseDialog):
    """Chooses the remaining structures of the RTSTRUCTs that are already loaded."""

    def __init__(self, groups):
        _BaseDialog.__init__(self, "Add Structures", "Add")
        row = qt.QHBoxLayout()
        self.checklists = []
        for label, rois in groups:
            group = qt.QGroupBox(label)
            group_layout = qt.QVBoxLayout(group)
            checklist = _StructureChecklist()
            checklist.setRois(rois, check_suggested=False)
            group_layout.addWidget(checklist.widget)
            row.addWidget(group)
            self.checklists.append(checklist)
        self.layout.addLayout(row)

    def _onAccept(self, *args):
        self.selection = [checklist.selectedNumbers() for checklist in self.checklists]
        self.dialog.accept()


class _DashedContours(VTKObservationMixin):
    """Draws the structures of one segmentation as dashed contours in the slice views.

    Slicer can only draw solid segment outlines, so the closed surfaces are cut here with each slice plane.
    The segmentation itself is never modified. If anything fails, the solid outline of Slicer is restored,
    so that the contours never disappear."""

    DASH_PIXELS = 9.0
    GAP_PIXELS = 6.0

    def __init__(self):
        VTKObservationMixin.__init__(self)
        self.node = None
        self._views = {}  # slice view name -> dict(slice_node, view, renderer, actor, mapper)
        self._surfaces = {}  # segment ID -> (cache key, surface, bounds)
        self._timer = qt.QTimer()
        self._timer.setSingleShot(True)
        self._timer.setInterval(0)
        self._timer.connect('timeout()', self._updateAllViews)
        self._layout_connected = False

    # --- Activation ---
    def isActive(self, node):
        return node is not None and node == self.node

    def setNode(self, node):
        if node == self.node:
            return
        self._deactivate()
        if node is None or not self._isSupported(node):
            return
        try:
            self.node = node
            self._createViews()
            segmentation_events = slicer.vtkSegmentation
            for event in (slicer.vtkMRMLTransformableNode.TransformModifiedEvent, segmentation_events.SegmentAdded,
                          segmentation_events.SegmentRemoved, segmentation_events.SegmentModified):
                self.addObserver(node, event, self._scheduleUpdate)
            self.addObserver(node.GetDisplayNode(), vtk.vtkCommand.ModifiedEvent, self._scheduleUpdate)
            # A saved scene must show the contours even without this module
            self.addObserver(slicer.mrmlScene, slicer.mrmlScene.StartSaveEvent, self._onStartSave)
            self.addObserver(slicer.mrmlScene, slicer.mrmlScene.EndSaveEvent, self._onEndSave)
            if not self._layout_connected:
                slicer.app.layoutManager().connect('layoutChanged(int)', self._onLayoutChanged)
                self._layout_connected = True
            node.GetDisplayNode().SetVisibility2DOutline(False)
            self._updateAllViews()
        except Exception as e:
            self._fail(e)

    def cleanup(self):
        self._deactivate()
        self._timer.stop()
        if self._layout_connected:
            slicer.app.layoutManager().disconnect('layoutChanged(int)', self._onLayoutChanged)
            self._layout_connected = False

    @staticmethod
    def _surfaceName():
        return slicer.vtkSegmentationConverter.GetSegmentationClosedSurfaceRepresentationName()

    def _isSupported(self, node):
        """SlicerRT skips the closed surfaces of extremely large structure sets."""
        return bool(node.GetDisplayNode()) and node.GetSegmentation().ContainsRepresentation(self._surfaceName())

    def _deactivate(self):
        node, self.node = self.node, None
        self._removeViews()
        self.removeObservers()
        self._surfaces = {}
        if node is not None and node.GetDisplayNode():
            node.GetDisplayNode().SetVisibility2DOutline(True)

    def _fail(self, error):
        logging.error(f"Dashed contours are not available, using solid contours: {error}")
        if self.node is not None and self.node.GetDisplayNode():
            # Without dashes, a thicker line is what tells RT1 apart
            self.node.GetDisplayNode().SetSliceIntersectionThickness(4)
        self._deactivate()

    # --- Events ---
    def _scheduleUpdate(self, caller=None, event=None):
        self._timer.start()

    def _onLayoutChanged(self, *args):
        if self.node is None:
            return
        try:
            self._removeViews()
            self._createViews()
        except Exception as e:
            self._fail(e)
            return
        self._scheduleUpdate()

    def _onStartSave(self, caller=None, event=None):
        if self.node is not None and self.node.GetDisplayNode():
            self.node.GetDisplayNode().SetVisibility2DOutline(True)

    def _onEndSave(self, caller=None, event=None):
        if self.node is not None and self.node.GetDisplayNode():
            self.node.GetDisplayNode().SetVisibility2DOutline(False)

    # --- Slice views ---
    def _createViews(self):
        layout_manager = slicer.app.layoutManager()
        for name in layout_manager.sliceViewNames():
            slice_widget = layout_manager.sliceWidget(name)
            mapper = vtk.vtkPolyDataMapper2D()
            mapper.SetScalarModeToUseCellData()
            mapper.SetInputData(vtk.vtkPolyData())
            actor = vtk.vtkActor2D()
            actor.SetMapper(mapper)
            view = slice_widget.sliceView()
            renderer = view.renderWindow().GetRenderers().GetFirstRenderer()
            renderer.AddViewProp(actor)
            slice_node = slice_widget.sliceLogic().GetSliceNode()
            self._views[name] = {"slice_node": slice_node, "view": view, "renderer": renderer,
                                 "actor": actor, "mapper": mapper}
            self.addObserver(slice_node, vtk.vtkCommand.ModifiedEvent, self._onSliceModified)

    def _removeViews(self):
        for item in self._views.values():
            self.removeObserver(item["slice_node"], vtk.vtkCommand.ModifiedEvent, self._onSliceModified)
            item["renderer"].RemoveViewProp(item["actor"])
            item["view"].scheduleRender()
        self._views = {}

    def _onSliceModified(self, caller, event=None):
        try:
            for item in list(self._views.values()):
                if item["slice_node"] == caller:
                    self._updateView(item)
        except Exception as e:
            self._fail(e)

    def _updateAllViews(self):
        if self.node is None:
            return
        try:
            for item in list(self._views.values()):
                self._updateView(item)
                item["view"].scheduleRender()
        except Exception as e:
            self._fail(e)

    # --- Geometry ---
    def _nodeToWorld(self):
        """Returns (matrix, transform): matrix for linear transforms, general transform for deformable ones."""
        matrix = vtk.vtkMatrix4x4()
        parent = self.node.GetParentTransformNode()
        if parent is None:
            return matrix, None
        if parent.IsTransformToWorldLinear():
            parent.GetMatrixTransformToWorld(matrix)
            return matrix, None
        transform = vtk.vtkGeneralTransform()
        slicer.vtkMRMLTransformNode.GetTransformBetweenNodes(parent, None, transform)
        return matrix, transform

    def _surface(self, segment_id, segment, transform):
        """Surface of a segment and its bounds. Deformed surfaces are cached because they are slow to compute."""
        surface = segment.GetRepresentation(self._surfaceName())
        if surface is None or surface.GetNumberOfPoints() == 0:
            return None, None
        parent = self.node.GetParentTransformNode()
        key = (surface, surface.GetMTime(), (parent, parent.GetTransformToWorldMTime()) if transform else None)
        cached = self._surfaces.get(segment_id)
        if cached is None or cached[0] != key:
            if transform:
                warper = vtk.vtkTransformPolyDataFilter()
                warper.SetInputData(surface)
                warper.SetTransform(transform)
                warper.Update()
                surface = warper.GetOutput()
            cached = (key, surface, surface.GetBounds())
            self._surfaces[segment_id] = cached
        return cached[1], cached[2]

    def _updateView(self, item):
        import numpy as np
        from vtk.util.numpy_support import vtk_to_numpy
        display_node = self.node.GetDisplayNode()
        actor = item["actor"]
        slice_node = item["slice_node"]
        visible = bool(display_node and display_node.GetVisibility() and display_node.GetVisibility2D()
                       and display_node.IsDisplayableInView(slice_node.GetID()))
        actor.SetVisibility(visible)
        if not visible:
            return
        actor.GetProperty().SetLineWidth(display_node.GetSliceIntersectionThickness())

        # The cut is done in the coordinates of the segmentation, so linear transforms need no surface copy
        node_to_world, transform = self._nodeToWorld()
        world_to_node = vtk.vtkMatrix4x4()
        vtk.vtkMatrix4x4.Invert(node_to_world, world_to_node)
        xy_to_node = vtk.vtkMatrix4x4()
        vtk.vtkMatrix4x4.Multiply4x4(world_to_node, slice_node.GetXYToRAS(), xy_to_node)
        node_to_xy = vtk.vtkMatrix4x4()
        vtk.vtkMatrix4x4.Invert(xy_to_node, node_to_xy)
        to_node = np.array([[xy_to_node.GetElement(r, c) for c in range(4)] for r in range(4)])
        to_xy = np.array([[node_to_xy.GetElement(r, c) for c in range(4)] for r in range(4)])
        origin = to_node[:3, 3]
        normal = np.cross(to_node[:3, 0], to_node[:3, 1])
        length = np.linalg.norm(normal)
        if length == 0:
            return
        normal = normal / length

        starts, ends, colors = [], [], []
        segmentation = self.node.GetSegmentation()
        for i in range(segmentation.GetNumberOfSegments()):
            segment_id = segmentation.GetNthSegmentID(i)
            if not (display_node.GetSegmentVisibility(segment_id)
                    and display_node.GetSegmentVisibility2DOutline(segment_id)):
                continue
            segment = segmentation.GetSegment(segment_id)
            surface, bounds = self._surface(segment_id, segment, transform)
            if surface is None:
                continue
            corners = np.array([[x, y, z] for x in bounds[0:2] for y in bounds[2:4] for z in bounds[4:6]])
            distances = (corners - origin) @ normal
            if distances.min() > 0 or distances.max() < 0:
                continue
            plane = vtk.vtkPlane()
            plane.SetOrigin(*origin)
            plane.SetNormal(*normal)
            cutter = vtk.vtkCutter()
            cutter.SetInputData(surface)
            cutter.SetCutFunction(plane)
            stripper = vtk.vtkStripper()
            stripper.SetInputConnection(cutter.GetOutputPort())
            stripper.JoinContiguousSegmentsOn()
            stripper.SetMaximumLength(100000)
            stripper.Update()
            contour = stripper.GetOutput()
            if contour.GetNumberOfPoints() == 0:
                continue
            points = vtk_to_numpy(contour.GetPoints().GetData()).astype(float)
            points = (points @ to_xy[:3, :3].T + to_xy[:3, 3])[:, :2]
            opacity = (display_node.GetSegmentOpacity2DOutline(segment_id) * display_node.GetOpacity2DOutline()
                       * display_node.GetOpacity())
            color = [int(round(255 * c)) for c in segment.GetColor()] + [int(round(255 * opacity))]
            ids = vtk.vtkIdList()
            lines = contour.GetLines()
            lines.InitTraversal()
            while lines.GetNextCell(ids):
                line = points[[ids.GetId(k) for k in range(ids.GetNumberOfIds())]]
                line_starts, line_ends = self.dashPolyline(line, self.DASH_PIXELS, self.GAP_PIXELS)
                starts.append(line_starts)
                ends.append(line_ends)
                colors.append(np.tile(np.array(color, dtype=np.uint8), (len(line_starts), 1)))
        item["mapper"].SetInputData(self._linesPolyData(starts, ends, colors))

    @staticmethod
    def dashPolyline(points, dash, gap):
        """Splits a polyline (N x 2, pixels) into the line segments covered by the dashes."""
        import numpy as np
        steps = np.linalg.norm(np.diff(points, axis=0), axis=1)
        keep = np.concatenate([[True], steps > 1e-6])
        points = points[keep]
        if len(points) < 2:
            return np.zeros((0, 2)), np.zeros((0, 2))
        position = np.concatenate([[0.0], np.cumsum(np.linalg.norm(np.diff(points, axis=0), axis=1))])
        total = position[-1]
        # A whole number of periods, so that closed contours have no irregular dash at the seam.
        # Very small contours still get two dashes.
        count = max(2, int(round(total / (dash + gap))))
        period = total / count
        dash = period * dash / (dash + gap)
        dash_starts = np.arange(count) * period
        breaks = np.unique(np.concatenate([position, dash_starts, dash_starts + dash]))
        middle = (breaks[:-1] + breaks[1:]) / 2.0
        inside = (middle % period) < dash
        xy = np.column_stack([np.interp(breaks, position, points[:, 0]), np.interp(breaks, position, points[:, 1])])
        return xy[:-1][inside], xy[1:][inside]

    @staticmethod
    def _linesPolyData(starts, ends, colors):
        import numpy as np
        from vtk.util.numpy_support import numpy_to_vtk, numpy_to_vtkIdTypeArray
        poly_data = vtk.vtkPolyData()
        count = sum(len(s) for s in starts)
        if count == 0:
            return poly_data
        xyz = np.zeros((2 * count, 3))
        xyz[0::2, :2] = np.concatenate(starts)
        xyz[1::2, :2] = np.concatenate(ends)
        points = vtk.vtkPoints()
        points.SetData(numpy_to_vtk(xyz, deep=True))
        cells = np.column_stack([np.full(count, 2), np.arange(count) * 2, np.arange(count) * 2 + 1]).astype(np.int64)
        lines = vtk.vtkCellArray()
        lines.ImportLegacyFormat(numpy_to_vtkIdTypeArray(cells.ravel(), deep=True))
        poly_data.SetPoints(points)
        poly_data.SetLines(lines)
        poly_data.GetCellData().SetScalars(numpy_to_vtk(np.concatenate(colors), deep=True))
        return poly_data


class _DvhWheelZoomFilter(qt.QObject):
    """Bounded wheel zoom in the DVH view. It also refits the legend when the view is resized."""

    def __init__(self, widget):
        qt.QObject.__init__(self)
        self._widget = widget

    def eventFilter(self, obj, event):
        if event.type() == qt.QEvent.Wheel:
            try:
                return bool(self._widget._onDvhWheel(event))
            except Exception as e:
                logging.warning(f"DVH wheel zoom error: {e}")
                return False
        if event.type() == qt.QEvent.Resize:
            self._widget._onDvhViewResized()
        return False


class _ClinicalReport:
    """Draws the clinical report on A4 pages.

    The content is first laid out as a list of drawing operations per page, so that rows are never split
    between pages, table headers are repeated and the footer knows the number of pages.
    All coordinates are integers in hundredths of a millimeter."""

    PAGE_WIDTH, PAGE_HEIGHT = 21000, 29700
    LEFT, WIDTH = 1500, 18000
    TOP, BOTTOM = 1500, 27000  # Limits of the content; the footer goes below
    CELL_MARGIN = 150
    LINE_SPACING = 1.25

    DARK, TEXT, GRAY = "#2c3e50", "#333333", "#6b7780"
    ACCENT, TUMOR = "#2471a3", "#b9500a"
    LINE, STRIPE, GROUP = "#cfd6dc", "#f6f8fa", "#e3edf5"

    DISCLAIMER = (
        "DISCLAIMER: For research and educational purposes only. Not cleared for clinical use by any regulatory "
        "body (FDA, CE, etc.).",
        "Voxel-based radiobiology and overlap priorities were applied during EQD2 accumulation. "
        "Please review all EQD2 and BED summations clinically before use.",
    )

    def __init__(self, data):
        self.data = data
        self.pages = []
        self.y = 0
        self._fonts = {}
        self._newPage()
        self._addTitle()
        self._addPatient()
        self._addTreatments()
        self._addMetrics()
        if data["dvh"]:
            self._addDvh(data["dvh"])

    def write(self, path):
        printer = qt.QPrinter(qt.QPrinter.HighResolution)
        printer.setOutputFormat(qt.QPrinter.PdfFormat)
        printer.setOutputFileName(path)
        printer.setPageSize(qt.QPageSize(qt.QPageSize.A4))
        printer.setFullPage(True)
        painter = qt.QPainter()
        if not painter.begin(printer):
            raise RuntimeError(f"Cannot write {path}\nIf the file is open in a PDF viewer, close it and try again.")
        try:
            painter.setWindow(0, 0, self.PAGE_WIDTH, self.PAGE_HEIGHT)
            for index, operations in enumerate(self.pages):
                if index > 0:
                    printer.newPage()
                for operation in operations:
                    operation(painter)
                self._paintFooter(painter, index + 1)
        finally:
            painter.end()

    # ---------------------------------------- Basic drawing ----------------------------------------
    def _font(self, points, bold=False):
        """Font and metrics. The size is set in page units, so it does not depend on the printer resolution."""
        key = (points, bold)
        if key not in self._fonts:
            font = qt.QFont("Arial")
            font.setPixelSize(int(round(points * 2540 / 72.0)))
            font.setBold(bold)
            self._fonts[key] = (font, qt.QFontMetrics(font))
        return self._fonts[key]

    def _textWidth(self, text, points, bold=False):
        return self._font(points, bold)[1].horizontalAdvance(text)

    def _lineHeight(self, points):
        return int(points * 2540 / 72.0 * self.LINE_SPACING)

    def _paintText(self, painter, x, y, width, height, text, points, bold=False, color=TEXT, align="left"):
        horizontal = {"left": qt.Qt.AlignLeft, "center": qt.Qt.AlignHCenter, "right": qt.Qt.AlignRight}[align]
        painter.setFont(self._font(points, bold)[0])
        painter.setPen(qt.QPen(qt.QColor(color)))
        painter.drawText(int(x), int(y), int(width), int(height),
                         int(horizontal) | int(qt.Qt.AlignVCenter) | int(qt.Qt.TextSingleLine), text)

    @staticmethod
    def _paintLine(painter, x0, y0, x1, y1, color, width=15):
        pen = qt.QPen(qt.QColor(color))
        pen.setWidth(width)
        painter.setPen(pen)
        painter.drawLine(int(x0), int(y0), int(x1), int(y1))

    @staticmethod
    def _paintRect(painter, x, y, width, height, color):
        painter.fillRect(int(x), int(y), int(width), int(height), qt.QBrush(qt.QColor(color)))

    def _text(self, *args, **kwargs):
        self.pages[-1].append(lambda painter: self._paintText(painter, *args, **kwargs))

    def _line(self, *args):
        self.pages[-1].append(lambda painter: self._paintLine(painter, *args))

    def _rect(self, *args):
        self.pages[-1].append(lambda painter: self._paintRect(painter, *args))

    def _wrap(self, text, width, points, bold=False):
        """Splits the text into lines that fit in the width, preferably after a space, '_' or '-'."""
        lines, current = [], ""
        for part in re.findall(r"[^\s_-]*[\s_-]?", text):
            if current and self._textWidth((current + part).rstrip(), points, bold) > width:
                lines.append(current.rstrip())
                current = ""
            while self._textWidth(part.rstrip(), points, bold) > width and len(part) > 1:
                n = len(part) - 1
                while n > 1 and self._textWidth(part[:n], points, bold) > width:
                    n -= 1
                lines.append(part[:n])
                part = part[n:]
            current += part
        if current.strip() or not lines:
            lines.append(current.rstrip())
        return lines

    def _elide(self, text, width, points):
        if self._textWidth(text, points) <= width:
            return text
        while len(text) > 1 and self._textWidth(text + "...", points) > width:
            text = text[:-1]
        return text + "..."

    # ---------------------------------------- Page structure ----------------------------------------
    def _newPage(self):
        self.pages.append([])
        self.y = self.TOP
        if len(self.pages) > 1:
            # Patient identification on every page, in case the printed sheets are separated
            patient_id = f"  |  ID: {self.data['patient_id']}"
            available = self.WIDTH - 6500 - self._textWidth(patient_id, 8)
            patient = self._elide(self.data['patient_name'], available, 8) + patient_id
            self._text(self.LEFT, self.y, 6500, 400, "RadReirradiation Clinical Report", 8, True, self.DARK)
            self._text(self.LEFT + 6500, self.y, self.WIDTH - 6500, 400, patient, 8, False, self.GRAY, "right")
            self._line(self.LEFT, self.y + 500, self.LEFT + self.WIDTH, self.y + 500, self.LINE)
            self.y += 900

    def _paintFooter(self, painter, page):
        y = self.BOTTOM + 300
        self._paintLine(painter, self.LEFT, y, self.LEFT + self.WIDTH, y, self.LINE)
        y += 150
        for index, line in enumerate(self.DISCLAIMER):
            self._paintText(painter, self.LEFT, y, self.WIDTH, 320, line, 7, index == 0, self.GRAY)
            y += 330
        self._paintText(painter, self.LEFT, y, 14000, 320,
                        f"Generated by RadReirradiation for 3D Slicer on {self.data['date']}", 7, False, self.GRAY)
        self._paintText(painter, self.LEFT + 14000, y, self.WIDTH - 14000, 320,
                        f"Page {page} of {len(self.pages)}", 7, True, self.GRAY, "right")

    def _heading(self, title, needed=0):
        """Section title. Starts a new page if the title and the needed height below do not fit."""
        if self.y + 900 + needed > self.BOTTOM:
            self._newPage()
        self._text(self.LEFT, self.y, self.WIDTH, 600, title, 12, True, self.ACCENT)
        self.y += 750

    def _note(self, text, color=GRAY):
        for line in self._wrap(text, self.WIDTH, 8):
            self._text(self.LEFT, self.y, self.WIDTH, 380, line, 8, False, color)
            self.y += 380
        self.y += 100

    def _table(self, columns, groups, padding=110):
        """Table with a header that is repeated on every page.
        columns: (title, width, align). groups: (title or None, rows); each row is a list of
        texts or (text, bold, color) tuples."""
        points = 9
        line_height = self._lineHeight(points)
        inner = [width - 2 * self.CELL_MARGIN for _, width, _ in columns]

        def layout(row, bold=False, color=self.TEXT):
            cells = [cell if isinstance(cell, tuple) else (cell, bold, color) for cell in row]
            wrapped = [self._wrap(cell[0], width, points, cell[1]) for cell, width in zip(cells, inner)]
            return cells, wrapped, max(len(lines) for lines in wrapped) * line_height + 2 * padding

        def draw(laid_out, background=None):
            cells, wrapped, height = laid_out
            if background:
                self._rect(self.LEFT, self.y, self.WIDTH, height, background)
            x = self.LEFT
            for (_, width, align), (_, bold, color), lines in zip(columns, cells, wrapped):
                y = self.y + (height - len(lines) * line_height) // 2
                for line in lines:
                    self._text(x + self.CELL_MARGIN, y, width - 2 * self.CELL_MARGIN, line_height, line, points,
                               bold, color, align)
                    y += line_height
                x += width
            self.y += height
            self._line(self.LEFT, self.y, self.LEFT + self.WIDTH, self.y, self.LINE)

        header = layout([title for title, _, _ in columns], True, "#ffffff")

        def draw_group(title):
            height = line_height + 2 * padding
            self._rect(self.LEFT, self.y, self.WIDTH, height, self.GROUP)
            self._text(self.LEFT + self.CELL_MARGIN, self.y, self.WIDTH - 2 * self.CELL_MARGIN, height, title, points,
                       True, self.DARK)
            self.y += height

        draw(header, self.DARK)
        for title, rows in groups:
            for index, row in enumerate(rows):
                laid_out = layout(row)
                # The title of a group always stays with its first row
                needed = laid_out[2] + (line_height + 2 * padding if title and index == 0 else 0)
                new_page = self.y + needed > self.BOTTOM
                if new_page:
                    self._newPage()
                    draw(header, self.DARK)
                if title and (index == 0 or new_page):
                    draw_group(title if index == 0 else f"{title} (continued)")
                draw(laid_out, self.STRIPE if index % 2 else None)
        self.y += 600

    # ---------------------------------------- Sections ----------------------------------------
    def _addTitle(self):
        self._text(self.LEFT, self.y, self.WIDTH, 800, "RadReirradiation Clinical Report", 18, True, self.DARK)
        self._text(self.LEFT, self.y + 800, self.WIDTH, 450, f"Analysis date: {self.data['date']}", 9, False, self.GRAY)
        self._line(self.LEFT, self.y + 1400, self.LEFT + self.WIDTH, self.y + 1400, self.ACCENT, 50)
        self.y += 1800

    def _addPatient(self):
        half = self.WIDTH // 2
        texts = [self._wrap(self.data[key], half - 2 * self.CELL_MARGIN, 12, True)
                 for key in ("patient_name", "patient_id")]
        line_height = self._lineHeight(12)
        height = 650 + max(len(lines) for lines in texts) * line_height
        self._rect(self.LEFT, self.y, self.WIDTH, height, self.STRIPE)
        for index, (label, lines) in enumerate(zip(("PATIENT NAME", "PATIENT ID"), texts)):
            x = self.LEFT + index * half + self.CELL_MARGIN
            self._text(x, self.y + 120, half, 330, label, 7, True, self.GRAY)
            for number, line in enumerate(lines):
                self._text(x, self.y + 470 + number * line_height, half - 2 * self.CELL_MARGIN, line_height, line,
                           12, True, self.DARK)
        self.y += height + 500

    def _addTreatments(self):
        data, setup = self.data, self.data["setup"]
        label = 4600
        value = (self.WIDTH - label) // 2
        self._heading("1. Treatments and Registration")

        def bold(text):
            return text, True, self.TEXT

        has_boost = setup["boost_a"] or setup["boost_b"]
        rows = [
            [bold("Treatment date"), data["date_rt1"], data["date_rt2"]],
            [bold("Base dose" if has_boost else "Dose"), setup["dose_a"], setup["dose_b"]],
            [bold("Base fractions" if has_boost else "Fractions"), str(setup["fx_a"]), str(setup["fx_b"])],
        ]
        if has_boost:
            rows += [
                [bold("Boost dose"), setup["boost_a"] or "None", setup["boost_b"] or "None"],
                [bold("Boost fractions"), str(setup["fx_boost_a"]) if setup["boost_a"] else "-",
                 str(setup["fx_boost_b"]) if setup["boost_b"] else "-"],
            ]
        self._table([("", label, "left"), ("RT1: Previous treatment", value, "left"),
                     ("RT2: Current treatment", value, "left")], [(None, rows)])
        self.y -= 600  # The general data continue the table

        for index, (title, text) in enumerate((("Time between treatments", data["elapsed"]),
                                               ("Structure set", data["rtstruct"]),
                                               ("Registration", data["registration"]))):
            lines = self._wrap(text, self.WIDTH - label - 2 * self.CELL_MARGIN, 9, index == 0)
            line_height = self._lineHeight(9)
            height = len(lines) * line_height + 220
            if index == 0:
                self._rect(self.LEFT, self.y, self.WIDTH, height, self.GROUP)
            self._text(self.LEFT + self.CELL_MARGIN, self.y, label, height, title, 9, True)
            for number, line in enumerate(lines):
                self._text(self.LEFT + label + self.CELL_MARGIN, self.y + 110 + number * line_height,
                           self.WIDTH - label, line_height, line, 9, index == 0)
            self.y += height
            self._line(self.LEFT, self.y, self.LEFT + self.WIDTH, self.y, self.LINE)
        self.y += 600

    @staticmethod
    def _grouped(items):
        """RT2 structures first, then RT1."""
        groups = (("RT2: Current structures", [item for item in items if not item["previous"]]),
                  ("RT1: Previous structures", [item for item in items if item["previous"]]))
        return [group for group in groups if group[1]]

    def _addMetrics(self):
        self._heading("2. Cumulative EQD2 Metrics", 3000)
        self._note(f"Dose volume: {self.data['metrics_dose']}")
        groups = []
        for title, structures in self._grouped(self.data["structures"]):
            rows = []
            # Tumor volumes first; otherwise the order of the metrics table is kept
            for item in sorted(structures, key=lambda s: s["role"] != "Tumor"):
                role = (item["role"], True, self.TUMOR) if item["role"] == "Tumor" else item["role"]
                rows.append([(item["name"], True, self.TEXT), role, item["alpha_beta"], item["recovery"],
                             item["dmax"], item["dmean"]])
            groups.append((title, rows))
        dmax_title = self.data["dmax_title"]
        if "(Gy)" not in dmax_title:
            dmax_title += " (Gy)"
        self._table([("Structure", 6000, "left"), ("Role", 2000, "left"), ("\u03b1/\u03b2 (Gy)", 2100, "center"),
                     ("Recovery", 2100, "center"), (dmax_title, 3400, "right"), ("DMean (Gy)", 2400, "right")],
                    groups, padding=80)

    # ---------------------------------------- DVH ----------------------------------------
    @staticmethod
    def _ticks(start, end, target=8):
        """Round tick values inside [start, end] and the number of decimals that they need."""
        import math
        raw = (end - start) / float(target)
        magnitude = 10.0 ** math.floor(math.log10(raw))
        step = next(m * magnitude for m in (1, 2, 5, 10) if m * magnitude >= raw * 0.999)
        first, last = math.ceil(start / step - 1e-6), math.floor(end / step + 1e-6)
        return [n * step for n in range(first, last + 1)], max(0, -int(math.floor(math.log10(step) + 1e-9)))

    @staticmethod
    def _printColor(color):
        """Darkens very light colors, which would not be visible on white paper."""
        luminance = 0.299 * color[0] + 0.587 * color[1] + 0.114 * color[2]
        factor = 0.75 / luminance if luminance > 0.75 else 1.0
        return qt.QColor(*[int(round(min(1.0, c * factor) * 255)) for c in color])

    def _curvePen(self, curve):
        """Same convention as the contours and the DVH view: RT1 dashed, RT2 solid."""
        pen = qt.QPen(self._printColor(curve["color"]))
        pen.setWidth(35)
        pen.setCapStyle(qt.Qt.FlatCap)
        pen.setStyle(qt.Qt.DashLine if curve["previous"] else qt.Qt.SolidLine)
        return pen

    def _addDvh(self, dvh):
        gap, sample = 200, 900
        row_height = 440
        longest = max(self._textWidth(curve["name"], 8) for curve in dvh["curves"])
        # As many legend columns as the longest name allows
        n_columns = next((n for n in (4, 3, 2) if self.WIDTH // n - sample - 2 * gap >= longest), 1)
        column_width = self.WIDTH // n_columns
        groups = self._grouped(dvh["curves"])
        legend_height = sum(550 + row_height * -(-len(curves) // n_columns) for _, curves in groups)

        plot_height = 10000
        x_axis_height = 1300
        self._heading("3. Dose Volume Histogram (DVH)", 1300 + plot_height + x_axis_height + min(legend_height, 10000))
        note = f"Dose volume: {dvh['dose']}. Axis ranges as shown in the DVH view."
        if any(len(curve["bins"]) and curve["bins"][-1] > dvh["x_range"][1] for curve in dvh["curves"]):
            note += " Some curves continue beyond the dose range shown."
        self._note(note)
        if not dvh["same_dose"]:
            self._note("WARNING: the DVH and the metrics table were calculated from different dose volumes.", "#c0392b")

        left, width = self.LEFT + 1500, self.WIDTH - 1700
        top = self.y
        self.pages[-1].append(lambda painter: self._paintPlot(painter, dvh, left, top, width, plot_height))
        self.y += plot_height + x_axis_height

        for title, curves in groups:
            if self.y + 550 + row_height > self.BOTTOM:
                self._newPage()
            style = "dashed" if curves[0]["previous"] else "solid"
            self._text(self.LEFT, self.y, self.WIDTH, 450, f"{title} ({style} lines)", 8, True, self.DARK)
            self.y += 500
            for index, curve in enumerate(curves):
                column = index % n_columns
                if column == 0 and index > 0:
                    self.y += row_height
                if column == 0 and self.y + row_height > self.BOTTOM:
                    self._newPage()
                x = self.LEFT + column * column_width
                self.pages[-1].append(lambda painter, x=x, y=self.y + row_height // 2, curve=curve:
                                      self._paintLegendSample(painter, x, y, sample, curve))
                available = column_width - sample - 2 * gap
                self._text(x + sample + gap, self.y, column_width - sample - gap, row_height,
                           self._elide(curve["name"], available, 8), 8)
            self.y += row_height + 50

    def _paintLegendSample(self, painter, x, y, width, curve):
        pen = self._curvePen(curve)
        pen.setWidth(60)  # Thicker than the curve, so its color is easy to tell on screen
        painter.setPen(pen)
        painter.drawLine(int(x), int(y), int(x + width), int(y))

    def _paintPlot(self, painter, dvh, left, top, width, height):
        (x0, x1), (y0, y1) = dvh["x_range"], dvh["y_range"]
        bottom = top + height

        def to_x(dose):
            return left + (dose - x0) / (x1 - x0) * width

        def to_y(volume):
            return bottom - (volume - y0) / (y1 - y0) * height

        ticks, decimals = self._ticks(x0, x1, 10)
        for tick in ticks:
            x = to_x(tick)
            self._paintLine(painter, x, top, x, bottom, "#e4e8eb", 10)
            self._paintText(painter, x - 1000, bottom + 80, 2000, 400, f"{tick:.{decimals}f}", 8, align="center")
        ticks, decimals = self._ticks(y0, y1, 10)
        for tick in ticks:
            y = to_y(tick)
            self._paintLine(painter, left, y, left + width, y, "#e4e8eb", 10)
            self._paintText(painter, left - 1100, y - 200, 1000, 400, f"{tick:.{decimals}f}", 8, align="right")

        self._paintText(painter, left, bottom + 520, width, 450, "Dose EQD2 (Gy)", 9, True, align="center")
        painter.save()
        painter.translate(self.LEFT, bottom)
        painter.rotate(-90)
        self._paintText(painter, 0, 0, height, 400, dvh["y_title"], 9, True, align="center")
        painter.restore()

        painter.save()
        painter.setClipRect(int(left), int(top), int(width), int(height))
        for curve in dvh["curves"]:
            points = self._visiblePoints([to_x(float(d)) for d in curve["bins"]],
                                         [to_y(float(v)) for v in curve["vols"]], left, left + width)
            if len(points) < 2:
                continue
            path = qt.QPainterPath()
            path.moveTo(*points[0])
            for point in points[1:]:
                path.lineTo(*point)
            painter.setPen(self._curvePen(curve))
            painter.drawPath(path)
        painter.restore()

        for x_a, y_a, x_b, y_b in ((left, top, left, bottom), (left, bottom, left + width, bottom)):
            self._paintLine(painter, x_a, y_a, x_b, y_b, self.TEXT, 25)

    @staticmethod
    def _visiblePoints(xs, ys, left, right, tolerance=5):
        """Points of the curve inside the dose range (plus one on each side), without those closer than
        0.05 mm to the previous one, which only make the file larger."""
        first = max(0, sum(1 for x in xs if x < left) - 1)
        last = min(len(xs), sum(1 for x in xs if x <= right) + 1)
        points = []
        for index in range(first, last):
            x, y = xs[index], ys[index]
            if (not points or index == last - 1 or abs(x - points[-1][0]) > tolerance
                    or abs(y - points[-1][1]) > tolerance):
                points.append((x, y))
        return points


# ==========================================================
# 4. PRUEBAS AUTOMATIZADAS
# ==========================================================
class RadReirradiationTest(ScriptedLoadableModuleTest):
    def setUp(self):
        slicer.mrmlScene.Clear()

    def runTest(self):
        self.setUp()
        self.test_filteredStructureSet()
        self.test_clinicalReport()

    def test_clinicalReport(self):
        """The PDF report is written with many structures, with and without the DVH."""
        import shutil
        import tempfile

        names = [f"Structure {i}" for i in range(20)] + [f"Structure {i}_PREV" for i in range(20)]
        data = {
            "date": "January 01, 2026 - 12:00:00", "patient_name": "Test Patient", "patient_id": "0000",
            "date_rt1": "2024-01-01", "date_rt2": "2025-01-01", "elapsed": "12 months (366 days)",
            "rtstruct": "RTSTRUCT", "registration": "Native DICOM Coordinates", "metrics_dose": "EQD2",
            "dmax_title": "DMax 0.03cc",
            "setup": {"dose_a": "Dose 1", "dose_b": "Dose 2", "fx_a": 25, "fx_b": 5,
                      "boost_a": "Boost 1", "fx_boost_a": 5, "boost_b": None, "fx_boost_b": 0},
            "structures": [{"name": name, "previous": name.endswith("_PREV"), "role": "OAR", "alpha_beta": "3.0",
                            "recovery": "0 %", "dmax": "50.00", "dmean": "20.00"} for name in names],
            "dvh": None,
        }
        dvh = {
            "dose": "EQD2", "same_dose": True, "y_title": "Relative Volume (%)",
            "x_range": (0.0, 60.0), "y_range": (0.0, 105.0),
            "curves": [{"name": name, "color": (1.0, 1.0, 0.0), "previous": name.endswith("_PREV"),
                        "bins": [0.0, 20.0 + i, 50.0], "vols": [100.0, 50.0, 0.0]} for i, name in enumerate(names)],
        }
        folder = tempfile.mkdtemp()
        try:
            for index, dvh_data in enumerate((None, dvh)):
                path = os.path.join(folder, f"report{index}.pdf")
                _ClinicalReport(dict(data, dvh=dvh_data)).write(path)
                with open(path, "rb") as f:
                    self.assertEqual(f.read(4), b"%PDF")
        finally:
            shutil.rmtree(folder, ignore_errors=True)

    def test_filteredStructureSet(self):
        """The filtered RTSTRUCT keeps only the chosen ROIs, with identical contours, and leaves the source intact."""
        import shutil
        import tempfile
        import pydicom
        from pydicom.dataset import Dataset, FileDataset, FileMetaDataset
        from pydicom.uid import ExplicitVRLittleEndian, generate_uid

        structures = [(1, "BODY", "EXTERNAL"), (2, "Spinal Cord", "ORGAN"), (7, "PTV_60", "PTV"), (9, "z_Ring", "")]
        meta = FileMetaDataset()
        meta.MediaStorageSOPClassUID = "1.2.840.10008.5.1.4.1.1.481.3"
        meta.MediaStorageSOPInstanceUID = generate_uid()
        meta.TransferSyntaxUID = ExplicitVRLittleEndian
        ds = FileDataset(None, {}, file_meta=meta, preamble=b"\0" * 128)
        ds.SOPClassUID, ds.SOPInstanceUID = meta.MediaStorageSOPClassUID, meta.MediaStorageSOPInstanceUID
        ds.SeriesInstanceUID, ds.Modality = generate_uid(), "RTSTRUCT"
        ds.StructureSetROISequence, ds.ROIContourSequence, ds.RTROIObservationsSequence = [], [], []
        for number, name, roi_type in structures:
            roi, contours, contour, observation = Dataset(), Dataset(), Dataset(), Dataset()
            roi.ROINumber, roi.ROIName = number, name
            contour.ContourGeometricType, contour.NumberOfContourPoints = "CLOSED_PLANAR", 3
            contour.ContourData = [f"{number}.123456", "0", "0", "10", "0", "0", "10", "10.5", "0"]
            contours.ReferencedROINumber, contours.ContourSequence = number, [contour]
            observation.ObservationNumber, observation.ReferencedROINumber = number, number
            observation.RTROIInterpretedType = roi_type
            ds.StructureSetROISequence.append(roi)
            ds.ROIContourSequence.append(contours)
            ds.RTROIObservationsSequence.append(observation)

        logic = RadReirradiationLogic
        folder = tempfile.mkdtemp()
        try:
            source, target = os.path.join(folder, "source.dcm"), os.path.join(folder, "target.dcm")
            ds.save_as(source)
            with open(source, "rb") as f:
                source_bytes = f.read()
            self.assertEqual([(r["number"], r["bulky"]) for r in logic.readRoiList(source)],
                             [(1, True), (2, False), (7, False), (9, True)])
            logic.writeFilteredStructureSet(source, target, [2, 7])
            result = pydicom.dcmread(target)
            self.assertEqual(result.SOPInstanceUID, ds.SOPInstanceUID)
            self.assertEqual([r.ROIName for r in result.StructureSetROISequence], ["Spinal Cord", "PTV_60"])
            self.assertEqual([r.ReferencedROINumber for r in result.ROIContourSequence], [2, 7])
            self.assertEqual([r.ReferencedROINumber for r in result.RTROIObservationsSequence], [2, 7])
            for before, after in zip(ds.ROIContourSequence[1:3], result.ROIContourSequence):
                self.assertEqual(before.ContourSequence[0].ContourData, after.ContourSequence[0].ContourData)
            logic.writeFilteredStructureSet(source, target, [1], new_uids=True)
            result = pydicom.dcmread(target)
            self.assertNotEqual(result.SeriesInstanceUID, ds.SeriesInstanceUID)
            self.assertEqual(result.file_meta.MediaStorageSOPInstanceUID, result.SOPInstanceUID)
            with open(source, "rb") as f:
                self.assertEqual(source_bytes, f.read())
        finally:
            shutil.rmtree(folder, ignore_errors=True)
