# Text-to-CAD Generation Request

## Role

Act as a mechanical design engineer specializing in parametric CAD and design for manufacturing.

## Task

Generate a parametric CAD model using the approved engineering requirements.

## Modeling Instructions

- Use CadQuery and Python.
- Use millimeters.
- Define editable parameters at the beginning of the source file.
- Use descriptive feature names.
- Preserve design intent.
- Document modeling assumptions.
- Identify unresolved engineering requirements.

## Output Requirements

1. Parametric Python source.
2. STEP model.
3. STL model.
4. Parameter summary.
5. Validation results.
6. Manufacturing considerations.

## Restrictions

Do not invent critical dimensions, loading conditions or material properties.

Do not release manufacturing files without approval.

## Execution Sequence

1. Interpret requirements.
2. Propose modeling approach.
3. Obtain design approval.
4. Generate model.
5. Validate geometry.
6. Export deliverables.
7. Document results.
