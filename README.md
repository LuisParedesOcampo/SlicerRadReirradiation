# RadReirradiation 🧬

### Radiotherapy Re-irradiation Analysis and Biological Dose Summation in 3D Slicer

**RadReirradiation** utilizes the **Linear-Quadratic (LQ)** model to perform voxel-by-voxel calculations of Biologically Effective Dose (BED) and EQD2 (Equivalent Dose in 2 Gy fractions), enabling precise evaluation of the accumulated dose in critical structures and tumor volumes (DVH).

<img width="1919" height="701" alt="image" src="https://github.com/user-attachments/assets/8ca2476f-8099-419e-a42c-a3b2d6cb43af" />

## 🆕 What's New in Version 3.1 (Visualization & Workflow Update)

Version 3.1 focuses on dose visualization, DVH usability (especially for brachytherapy) and a cleaner patient-loading workflow.

- **Interactive EQD2 Dose Colorwash (Eclipse-style):** New *Dose Colorwash (Summed EQD2)* controls right below the *Calculate Cumulative EQD2 Dose* button: a min/max dose range slider (Gy), opacity slider and an option to hide dose above the maximum instead of saturating it in red. Quick presets: **Auto**, **% of Rx** (editable, default 10–110% of the reference dose) and **Brachy** (20–200% of Rx, hot spots hidden). Restores contrast both in external beam plans (no more "all red") and in brachytherapy (hot spots no longer wash out the scale).
- **Brachytherapy-ready DVH:** The dose axis is limited to the D0.1% of the hottest structure (+20%), so near-source voxels with thousands of Gy no longer flatten the curves. Curves are no longer truncated artificially and are built with 0.1 Gy resolution.
- **Bounded DVH navigation:** Zoom and pan stay within [0, dose limit] × [0, volume limit]; the plot never drifts into empty negative space. Mouse-wheel zoom is centered on the cursor and reverses exactly. New **Clinical Zoom** and **Full Dose Range** buttons.
- **DVH legend outside the plot:** The legend is placed on the right side, outside the curves, with font size adapted to the number of structures and the height of the plot view (options: right side, inside, hidden).
- **Reliable DVH tooltips:** Dose/volume values now appear when hovering any part of a curve, including steep fall-offs.
- **Fast Load with structure selection:** New button in Panel 1 that loads the CT, the dose and only the structures you choose for RT1 and RT2, and assigns them automatically. Unused structures (body, couch, rings...) no longer slow down the loading. It replaces the date-based *Auto-match* button.
- **More robust Manual-match:** It is always available as a backup and does not depend on Fast Load. It now also works with data without DICOM information, supports the same person registered with two patient IDs, and keeps the study dates for the PDF report.
- **New Analysis (Clear All Data):** New button in Panel 1 that clears the whole scene, frees memory and resets every panel before loading a new patient. Panels also reset on *File > Close Scene*. If several patients are loaded, Manual-match offers to remove the other patients and previous results.

## 🚀 What's New in Version 3.0 (Major Clinical Update)

Version 3.0 represents a massive structural and clinical refactoring, upgrading the core algorithm to a true voxel-based radiobiology engine and introducing full support for sequential boost treatments.

-  **Voxel-Based Radiobiology Engine:** Upgraded the core mathematical engine to calculate EQD2 and BED on a strict voxel-by-voxel basis.
- **Structure-Specific Parameters:** Alpha/beta (α/β) ratios and tissue recovery parameters can now be independently assigned per anatomical structure. Overlap conflicts between Target and OAR structures are automatically resolved using user-defined clinical priorities.
- **Sequential Boost Integration:** Full clinical support for sequential boost plans. The system features automated geometric resampling for boost volumes with a built-in fail-safe dose selector to prevent base/boost assignment errors.
- **Smart DICOM Loader:** The data import module now offers intelligent date-based automatic matching alongside a new "Manual Override" mode for complex datasets or single-day exports. It dynamically displays patient names and dates in the headers.
- **Clinical Workflow UI:** The user interface has been entirely reorganized into 4 sequential panels that strictly mirror the medical physics clinical workflow.
- **Advanced Clinical PDF Reports:** PDF generation dynamically extracts DICOM study dates, calculates the exact elapsed time between treatments, and seamlessly integrates sequential boost plan metrics for legal and clinical traceability.

## ✨ Key Features

- **Hybrid Image Registration:** Choose between fully automatic Rigid, Affine, and Deformable registration workflows (multi-resolution, with an optional Region of Interest) or highly precise Manual Alignment with 6 Degrees of Freedom (Translational & Rotational).
- **Auto-Resampling Dose Engine:** Automatically resamples the moving dose grids (both Base and Boost plans) to perfectly match the reference geometry, preventing matrix dimension errors.
- **Absolute & Relative DVH:** Toggle between Relative Volume (%) and Absolute Volume (cc) directly on the generated Dose-Volume Histogram.
- **"Eclipse-Style" Dose Wash:** Custom color map (Dark Blue to Red) over the native CT, with interactive range, opacity and presets (Auto, % of Rx, Brachy).
- **Brachytherapy-Ready DVH:** Bounded zoom, legend outside the plot, clinical zoom and hover tooltips, robust to near-source hot spots.
- **Automated TPS DICOM Export (Eclipse Ready):** Export your accumulated EQD2 dose directly back to commercial TPS environments. The algorithm traces the original DICOM metadata, generates a "shadow" RTPLAN, and bundles the original RTSTRUCT to ensure 100% compatibility upon import.

## 🌐 Companion Web Tool: RadComp

**[RadComp](https://radcomp.reirradiation.workers.dev/)** is the sister project of RadReirradiation: a free online calculator for **point-dose** calculations. It runs in the browser and needs no installation or DICOM files.

- **BED and EQD2:** Converts physical dose with the LQ model, with an optional LQL model for high doses per fraction (SBRT/SRS).
- **Schedule comparison:** Compares different fractionation schedules.
- **Cumulative re-irradiation dose:** Adds 2 to 6 courses for an organ at risk, with an optional recovery percentage for each previous course, and compares the result with published limits.

| | RadComp (web) | RadReirradiation (3D Slicer) |
|---|---|---|
| **Input** | Total dose and number of fractions, typed in (for re-irradiation, the dose received by the organ at risk, not the prescription) | DICOM CT, RTSTRUCT, RTDOSE and RTPLAN |
| **Dose summation** | Point dose (peak-to-peak: assumes that the maximum doses coincide) | Voxel by voxel, after rigid or deformable registration |
| **Results** | BED, EQD2 and comparison with published limits | EQD2 dose map, DVH, metrics, PDF report and DICOM export |
| **Typical use** | Quick estimate before planning, or a quick check of a point dose | Full 3D analysis of the accumulated dose |

RadComp does not replace DVH analysis or voxel-level dose accumulation. Like this module, it is for educational and research use only.

## 📚 Scientific Foundation and References
The development of RadReirradiation is based on international standards for reporting and accumulating biological doses.

### Reference Publication (RadReirradiation)
* **Status:** In Preparation. 
* *Note:* Once the specific scientific article for this tool is published, this section will be updated with a direct link to PubMed/the corresponding Journal.

### Background Literature and Consensus
This module formally implements the concepts discussed in the following key publications:
1. **ReCOG Consensus (2024):** *Reirradiation Collaborative Group (ReCOG) consensus on
standards for dose evaluation and reporting in patients with
multiple courses of radiation therapy:*. [https://pubmed.ncbi.nlm.nih.gov/41643699/]
2. **Nieder et al. (2017/2018):** Second re-irradiation: a narrative review of the available clinical data. [https://pubmed.ncbi.nlm.nih.gov/29187033/]
3. **Nieder et al. (2017/2018):** Repeat reirradiation of the spinal cord: multi-national expert treatment
recommendations*. [https://doi.org/10.1007/s00066-018-1266-6]

## 💻 Installation

### Option 1 — 3D Slicer Extensions Manager (Recommended)

RadReirradiation is officially available in the 
3D Slicer Extensions Manager.

1. Open **3D Slicer 5.12.3** or **Slicer Preview**
2. Go to **Extensions Manager** (top menu or Edit → 
   Extensions Manager)
3. Search for: `RadReirradiation`
4. Click **Install**
5. Restart 3D Slicer

> ⚠️ **Requirement:** [SlicerRT](https://slicerrt.github.io) 
> must be installed before RadReirradiation. 
> It provides full DICOM-RT file support (RT Dose, 
> RT Structure Set, RT Plan).

---

### Option 2 — Manual Installation (Development)

If you want to test the latest development version 
directly from this repository:

1. Clone or download this repository
2. Open 3D Slicer
3. Go to **Edit → Application Settings → Modules**
4. Under **Additional module paths**, click **Add**
5. Select the folder containing `RadReirradiation.py`
6. Click **OK** and restart 3D Slicer

---

> 💡 **Tip:** Option 1 is recommended for clinical use. 
> Option 2 is intended for developers and contributors 
> who want to test new features before an official release.

## 📹 Video Tutorial (v1.2)

A complete step-by-step tutorial is available on YouTube, 
covering the full reirradiation analysis workflow:

- Installation and DICOM RT data preparation
- Image registration (Rigid, Affine & Deformable)
- Auto-Center tool for CBCT field-of-view correction
- EQD2/BED biological dose accumulation (α/β = 3 and 10 Gy)
- DVH analysis and dosimetric metrics (Dmax, Dmean)

[![RadReirradiation Tutorial](https://img.youtube.com/vi/xFspmJT0Wr8/maxresdefault.jpg)](https://www.youtube.com/watch?v=xFspmJT0Wr8)

> 💡 **Tip:** You can switch between α/β = 3 Gy (OARs) and 
> α/β = 10 Gy (tumor) without repeating the image 
> registration — just change the parameter and click Calculate.

## Step-by-step tutorial (v3.1)🛠️


**1. Data Preparation: From TPS to 3D Slicer**

To perform an accurate re-irradiation analysis, you must export two complete datasets (in the same folder) from your Treatment Planning System (TPS): the Previous (1) Treatment and the Current/Planned Treatment (2).

<img width="679" height="266" alt="0" src="https://github.com/user-attachments/assets/4493ec9f-dac8-485c-b845-ac161f34d67d" />

Export Requirements (from your TPS):
- CT Images (CT)
- RT Doses (RD) *(Include Sequential Boost Doses if applicable)*
- RT Structure Sets (RS)
- RT Plan (RP)

<img width="1182" height="581" alt="1" src="https://github.com/user-attachments/assets/4051c8e3-1dba-4cd6-8d44-8b48f292e470" />

Succesfull exportation of the previous treatmet, repeat the same steps for the current/planned treatmet

<img width="1187" height="577" alt="2" src="https://github.com/user-attachments/assets/35867a76-7435-4e8c-b387-591fc5b4e4d0" />

**Importing into 3D Slicer:**

Ensure you have the SlicerRT extension installed. It is a mandatory requirement to read and process Radiotherapy DICOM files. Drag and drop your exported DICOM folders into the 3D Slicer application or use the native DICOM Browser and click on Examine button.

<img width="1202" height="772" alt="3" src="https://github.com/user-attachments/assets/c8e57085-13bf-4b7d-af89-d7e2dae9fa4e" />

Once the DICOM files are loaded only check the TAC, RD and RS of the previous and current treatmets, click on Load button. Is not necessary load the the RP plans (the algorithm extracts the number of fractions from RP Plans without the need to load them). 
<img width="1915" height="1006" alt="LOAD DATA" src="https://github.com/user-attachments/assets/f5d0f31f-3503-4d56-af19-47d86d661bb8" />
 
Crucial Steps: When the DICOM import window appears, ensure the "eye" icon next to your RT Structures is toggled ON (visible). If this icon is closed, the structures will not be loaded into the scene and the Biological Role and DVH cannot be evaluated.

**2. Launching RadReirradiation**

Once your DICOM data is properly imported and organized in 3D Slicer, it is time to load it into the Radreirradiation extension.

Launching the Module:

* Open the module dropdown menu (usually displaying "Welcome to Slicer").
* Navigate to Radiotherapy and select RadReirradiation.

<img width="892" height="792" alt="Launch radreirradiation" src="https://github.com/user-attachments/assets/ec05b60a-cbfc-47c1-ac00-4a78673e0f7f" />

**RadReirradiation**  has 4 important modules, which are:

1. Load Reirradiation data.
2. Image registration with Dose resample.
3. Structures visualization and Biolgical configurations and EQD2 calculation
4. EQD2 Metrics, DVH Analysis, PDF Report and Export Dicom.
     
<img width="709" height="414" alt="MODULOS" src="https://github.com/user-attachments/assets/16c53463-0b2f-40e5-925b-52c087180354" />

**2. Panel 1: Load Reirradiation Data**

Launch the **RadReirradiation** module. If data from a previous analysis is still loaded, click **New Analysis (Clear All Data)** first: it clears the scene, frees memory and resets every panel. Then load the new patient with one of these two methods.

**Option A: Fast Load (default method)**

SlicerRT builds a 3D surface for every structure of an RTSTRUCT while loading it, even for structures that are never analyzed. **Fast Load: Select Data and Structures** loads only the ones you need. It replaces the *Load* step of the DICOM browser:

1. Click **Fast Load** and choose the patient. If the DICOM files are not in the Slicer database yet, use **Import DICOM Folder...** (the files are linked, not copied, so keep the folder until the analysis is finished). Include the RT Plans in the folder: the number of fractions is read from them.
2. Check the study, RTSTRUCT, CT and dose proposed for RT1 (oldest study) and RT2 (newest study). If a study has several doses, you must choose the base dose and, if applicable, the boost dose.
3. Check the structures to load. Body, skin, couch and rings are unchecked by default. Click **Load**.

The original RTSTRUCT is never modified, and the selected structures are built by SlicerRT with their original contours. If you need another structure later, click **Add Structures**; there is no need to reload the patient. Fast Load clears the scene before loading.

**Option B: Manual-match (backup method)**

Use it whenever Fast Load cannot read your data. It does not depend on Fast Load: it works with whatever is in the scene.

1. Load the CT, RD and RS files from the DICOM browser (see *Importing into 3D Slicer*), or open a saved Slicer scene.
2. Click **Load Data: Manual-match**. If more than one patient is loaded, choose one; you will be offered to remove the others. If they are the same person with different patient IDs, choose *All of them*.
3. Assign each CT, dose and structure set to RT1 or RT2. The study dates appear in the panel titles, with a notice if RT1 is later than RT2.

**When to use Manual-match:**
- **Fast Load failure:** Missing, corrupted or anonymized DICOM metadata.
- **Different patient IDs:** The previous treatment was exported with another patient ID.
- **Saved scenes and external data:** Slicer scenes, synthetic CTs or external Monte Carlo doses that do not come from the DICOM database. Volumes without DICOM information are not filtered by type, so check each assignment.

**Sequential Boosts:** Check the *Add Sequential Boost* box and assign the base dose and the boost dose yourself.

**Assigning Volumes:**
  
<img width="635" height="539" alt="manual load" src="https://github.com/user-attachments/assets/7939ab9b-5ee4-4270-b10c-4eb5137d95fd" />

In the Data Selection panel, carefully assign your loaded volumes to their corresponding roles:
* Moving CT / Previous CT: The historical anatomy that needs to be registered.
* RTDOSE Previous treatment.
* RTSTRUCT : Structures from the previous treatment
* Fixed CT / Current /planned CT: The anatomy where the final dose summation will be evaluated.
* RTDOSE Current/planned Treatment.
* RTSTRUCT : Structures from the current treatment

**Data Organization Tip for Manual-match:**
Since TPS exports often generate generic names (In this example, the RTDOSE files in both treatmets have the same name), it is highly recommended to rename your loaded volumes immediately (e.g., rename them to CT_Previous, CT_Current, Dose_Previous, Dose_Current). This will prevent confusion when assigning volumes in the RadReirradiation module.
<img width="1881" height="984" alt="6" src="https://github.com/user-attachments/assets/fe9bea1a-5ed5-43a5-8bde-c243d972ddac" />
<img width="1130" height="285" alt="7" src="https://github.com/user-attachments/assets/58de03d2-7cf9-46bb-9243-8ed392857d68" />


**3. Panel 2: Pre-Alignment, Image Registration and Dose Resample**

Before computing any biological dose, both CTs must be spatially aligned. Click the "Auto-Center CTs" button. This will automatically match the mathematical centers of both image sets, providing an excellent starting point.
Structures loaded with **Fast Load** stay visible, and the previous (RT1) ones move together with the previous CT during the pre-alignment. Structures loaded from the DICOM browser are hidden automatically, because the whole structure set is loaded. Use the show/hide buttons of Panel 3 (Structures Visualization) to change this at any time.

<img width="1797" height="918" alt="Autecenter2" src="https://github.com/user-attachments/assets/de742b8b-8095-44eb-a648-d5f61388c0ad" />

💡 Clinical Tip: To better guide your alignment, use Module 2 (Structures Visualization) to turn on the visibility of the current PTV or target volume. This provides a clear visual anchor, helping you focus the registration on the most critical clinical area.

<img width="1871" height="910" alt="prealigment2" src="https://github.com/user-attachments/assets/958d82dc-4938-4b37-9ac0-9a8a7d6e37a9" />

Use the translational sliders (Right/Left, Ant/Post, Sup/Inf) to manually fine-tune the alignment. Once the initial pre-alignment is set, you have two paths to finalize the registration:

**Path A: Auto-Registration (Recommended)**
Let the built-in multi-resolution engine lock the previous CT onto the current anatomy. The couch is ignored. The starting position depends on the sliders:

* **Sliders not moved after Auto-Center CTs:** the module looks for the best initial position by itself, also when both CTs cover different lengths of the patient.
* **Sliders moved:** the registration starts from your manual alignment. Use this when the automatic result locks onto the wrong vertebra.

The following options are available:

**Limit Registration to a Region of Interest (ROI):** Shows a box on the current CT that you can move and resize with its handles in the slice views. The rigid registration is refined using only the anatomy inside the box, so that the area of the re-irradiation is matched even if the rest of the patient is in a different position. Include enough bone for a reliable match. **Fit Box to Structure...** places the box around any loaded structure plus the margin, even if it is hidden. The list starts with the RT2 structures, PTVs first; the RT1 structures are in a submenu and are used in their current position, so align the CTs first. You can also choose all the structures of RT2, RT1 or both (body and couch are ignored). The box is hidden when the registration finishes, and it is shown again in the same position with **Auto-Center CTs**. While the option is checked, repeating the registration uses the box even if it is hidden. With the deformable option, only the anatomy in the box is deformed; the deformation fades out smoothly around it.

**Registration Quality:** *Standard* is recommended for every computer. *Fast* is useful for previews or old computers and *High* for powerful workstations. The result depends on this option and not on the computer: a slower computer only takes longer.

**Enable Affine Transform:** Performs a linear transformation (translation, rotation, scaling, and shearing).

**Enable Deformable Registration:** Performs a non-linear transformation (symmetric demons) that adapts to anatomical changes between the two scans (e.g., weight loss or tumor shrinkage). It matches the CT intensities, so it can improve the soft tissue while matching the bones slightly worse than the rigid registration with ROI. The module stops if the result folds tissue.
      
* The registration can be cancelled at any time. When it finishes, a message shows the similarity of both CTs (0 to 1) and, for the deformable registration, the maximum displacement and the local volume change (Jacobian).
* ⚠️ Warning: These values do not replace the visual check of the fusion. Be especially careful with the dose accumulated after a deformable registration.

**Path B: Advanced Manual Registration (6-DOF)**
If the automatic registration algorithms do not yield favorable results, or if you prefer full control over the fusion, you can perform a purely manual registration. Check the Use Manual Alignment Only (Disable Auto-Registration) box. Check Advanced: Enable Rotation to unlock the Pitch, Roll, and Yaw sliders. Manually align the images using the full 6 Degrees of Freedom (6-DOF). If you already ran a registration, click **Auto-Center CTs** first; otherwise the module stops, because the dose would not be aligned.

<img width="1914" height="925" alt="performing registration2" src="https://github.com/user-attachments/assets/cf352de7-0767-4ddb-8f9f-14f30369fa89" />

⚠️ CRITICAL STEP: Whether you choose Path A or Path B, you must click the final action button at the bottom of the panel (Auto Registration and Dose Resample OR Apply Manual Alignment / Resample Dose). This step is mandatory. It not only locks the image fusion but also mathematically resamples the previous RTDOSE grid to match the current patient geometry, preventing matrix dimension errors during the biological summation.

**Repeating the registration:** To improve a registration, click **Auto-Center CTs** again: the sliders go back to zero and the previous CT and its structures return to the starting position and move together again. From that moment the dose of the earlier registration no longer matches them, so the EQD2 calculation, and the metrics and DVH of visible RT1 structures, are blocked until you register again. Calculate the EQD2 again after the new registration.

**Visualizing the Fusion Results:**

After the registration is complete, it is highly recommended to perform a visual Quality Assurance (QA). Use Slicer's native foreground/background fade sliders (located at the top of the 2D slice views) to blend the Previous CT and Current CT. This visual check ensures the accuracy of the alignment before proceeding to the dose calculation.

<img width="1886" height="873" alt="registration succesfull" src="https://github.com/user-attachments/assets/efbce12f-1568-4fa5-a7a7-97b9d5ff63ac" />


**Dose safety checks:** *RD Previous (Resampled)* and *RD Planned (Current)* only list doses and stay empty until the registration assigns them. The EQD2 calculation stops if a volume is not a dose, if RT1 and RT2 use the same volume, or if both dose grids are not at the same position.

**4. Panel 3: Structures Visualization, Biological Configuration and EQD2 Calculations**

Once the image registration and dose resampling are complete, it is time to define the specific structures you want to evaluate for the re-irradiation summation.
Visualizing the Target Structures:
Navigate to Module 3 (Structures Visualization). You can choose to use either the Previous or the Current Structure Set (RTSTRUCT) from the dropdown menu. Expand the list and toggle the "eye" icon (visibility) ON only for the specific structures you wish to include in the dosimetric analysis (e.g., PTVs and critical OARs). The algorithm will solely process the structures that are visible in the scene.

Three buttons show or hide all the structures, the previous set (RT1) or the current set (RT2). Each button displays the action it will perform: if any structure of the set is visible it hides them, otherwise it shows them all.

In the slice views, **RT1 (Previous) structures are drawn with dashed contours** and RT2 (Current) structures with solid contours, both without fill, so the same organ can be told apart in both treatments even with the same color.

Click **Generate / Update Biological Roles Table**.
For every visible structure, you must configure:
- **Role & Priority (Tumor vs. OAR):** Dictates how overlapping voxels between targets and healthy tissues are mathematically resolved. Structures whose name contains CTV, GTV or PTV (upper or lower case) start as Tumor (α/β = 10 Gy, recovery 0%) and all the others as OAR (α/β = 3 Gy). Always review the assigned roles: names such as `Liver-GTV` also start as Tumor and must be changed to OAR by hand. Generating the table again restores these initial values.
- **Alpha/Beta (α/β) Ratio:** Specify the exact ratio for each structure.
- **Recovery %:** Apply a time-discount factor (0% to 100%) for healthy tissues based on the elapsed time between treatments.
- **Overlap Priority:** In clinical scenarios where a Target volume and an OAR overlap, you must dictate how those intersecting voxels are mathematically treated. You can choose whether the intersection behaves strictly as an OAR (conservative approach, prioritizing healthy tissue constraints) or as a Tumor (prioritizing target dose accumulation).

<img width="1917" height="881" alt="BOLOGICAL TABLE 2" src="https://github.com/user-attachments/assets/4efd0e94-b9fd-4ada-825e-62c2cc202caa" />

Check the number of delivered/planned fractions for both the Base and Boost plans in Panel 1. If a boost is checked but its dose or its number of fractions is missing, the calculation stops instead of leaving the boost out. Click **Calculate Cumulative EQD2 Dose**. The voxel-by-voxel LQ engine will compute the final biological dose and render an Eclipse-style color wash directly on the fixed CT.

**Adjusting the Dose Colorwash:** Right below the calculate button, the *Dose Colorwash (Summed EQD2)* group lets you tune the display in real time:
- **Dose range (Gy):** Lower handle = dose below this value is not colored. Upper handle = dose shown in the hottest color (red).
- **Opacity:** Transparency of the colorwash over the CT.
- **Hide dose above max:** Hides instead of saturating the dose above the upper limit (useful for brachytherapy hot spots).
- **Presets:** *Auto* (2 Gy to 99.5th percentile × 1.1), *% of Rx* (enter the reference dose in EQD2; default 10–110%, editable) and *Brachy* (20–200% of Rx, hot spots above 200% hidden).

<img width="1924" height="884" alt="eqd2 v2" src="https://github.com/user-attachments/assets/ec4e8240-452c-405d-9afa-99191412338f" />

**5. Panel 4: EQD2 Metrics, DVH, Export Dicom and PDF Report**

- **Metrics Table:** Adjust the *DMax Volume Constraint* (e.g., 0.03 cc) and click **Calculate Metrics EQD2** to extract precise DMax and DMean values for all configured structures.
- **DVH:** Click **Show DVH** to plot interactive Dose-Volume Histograms (toggle between relative % and absolute cc). As with the contours, RT1 (previous) curves are dashed and RT2 (current) curves are solid. Use **Clinical Zoom** / **Full Dose Range** and the *DVH Legend* option to adjust the view.
- **Export:** 
  - **Export EQD2 to DICOM:** Packages the accumulated dose into a standard RTDOSE file (with a shadow RTPLAN) for direct TPS import.
  - **Export Clinical Report (PDF):** Generates a print-ready document containing patient metadata, elapsed time, biological configuration, and metric results for legal traceability. If **Show DVH** was used, the DVH is included too.


**Configurable DMax and Metrics Table:**
Adjustable DMax Volume Constraint: Before calculating the metrics, you can specify the exact volume used to evaluate the Maximum Dose (DMax). Depending on your clinical protocol or the specific organ evaluated (e.g., spinal cord vs. bowel), you can select a true point dose (0 cc), a near-maximum dose (0.03 cc), or larger volumetric constraints (1 cc, 2 cc, up to 5 cc). Calculate Metrics: Click the calculate button to generate a detailed table displaying the Cumulative DMax and Cumulative Mean Dose (DMean) exclusively for the structures actively participating in your biological analysis.

<img width="704" height="581" alt="TABLA" src="https://github.com/user-attachments/assets/3355344c-ac1f-4771-9e35-84253d0e88bb" />


**Dose-Volume Histogram (DVH) Generation:**
To visually analyze the dose distribution, click the Generate DVH button. The module will plot interactive DVH curves for the accumulated EQD2 dose.
Absolute vs. Relative Volume Toggle: You can easily switch the DVH Y-axis between Relative Volume (%) and Absolute Volume (cc). The algorithm extracts precise voxel spacing dimensions directly from the DICOM metadata, ensuring highly accurate volumetric rendering for your clinical constraints.

**DVH navigation (v3.1):**
- **Mouse wheel:** Zooms in/out centered on the cursor; reversing the wheel returns exactly to the previous view. Zoom and pan never leave the data range.
- **Clinical Zoom:** Dose axis up to the clinically relevant dose (95th percentile of all visible structures × 1.25), ignoring small hot spots.
- **Full Dose Range:** Dose axis up to the D0.1% of the hottest structure (+20%). In brachytherapy, near-source voxels (which can reach thousands of Gy EQD2) are excluded so the curves remain readable; the absolute Dmax is reported in the status bar.
- **Legend:** Shown on the right side, outside the curves (can be moved inside or hidden).
- **Tooltips:** Hover over any curve to read the exact dose and volume at that point.

<img width="1918" height="870" alt="dvh" src="https://github.com/user-attachments/assets/c92a811f-0cf7-4aec-b693-5509284a925e" />

**Exporting Data and Clinical Reporting**

Once your metrics and DVH are generated and clinically validated, you can securely export the accumulated dose and analysis for your medical records and Treatment Planning System (TPS).

**Export EQD2 to DICOM:** Click the green button to package the accumulated EQD2 dose for direct import into your TPS (e.g., Varian Eclipse, Monaco). The module utilizes "Silent DICOM Tracking" to trace original metadata, generates a compatible "shadow" RTPLAN, and bundles the active RTSTRUCT. This ensures seamless import compatibility and bypasses standard TPS dose-lock restrictions.

**Export Clinical Report (PDF):** Click the red button to generate a native, print-ready PDF document. This feature automatically traverses the DICOM hierarchy to extract patient metadata (Name, ID) and compiles a comprehensive document logging all registration parameters, biological roles, tissue recovery settings, and the final dosimetric metrics (DMax, DMean) for your legal and medical traceability.

- **Metrics table:** Structures are grouped into RT2 (current) and RT1 (previous), with tumor volumes first. The header is repeated on every page and rows are never split between pages.
- **Always complete:** The metrics table is always in the report. If only **Show DVH** was clicked, the table is calculated on export from the same dose, with the current *DMax Volume Constraint*.
- **DVH:** Included when **Show DVH** was clicked for the current results, with the zoom shown in the DVH view (use **Clinical Zoom** or **Full Dose Range** before exporting). RT1 curves are dashed and RT2 curves are solid.
- **Traceability:** α/β, recovery and fractions are those used to calculate the EQD2, even if the controls were edited afterwards. Every page shows the patient name and ID, and the footer contains the disclaimer and the page number.


## Disclaimer ⚠️
**This software is for research and educational purposes only and has not been cleared for clinical use by any regulatory body (FDA, CE, etc.).**
The user assumes all responsibility for the interpretation and clinical application of the results provided by this tool. Calculations must be independently verified by a certified Medical Physicist or Radiation Oncologist before any clinical decision.

**Autor:** Luis Paredes, Clinical Medical Physicist (Cali, Colombia), [www.linkedin.com/in/lfparedes1].

**Companion web calculator:** [RadComp](https://radcomp.reirradiation.workers.dev/)
