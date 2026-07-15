import os
from pathlib import Path

file_list = [filename for filename in os.listdir(Path("C:\\Users\\u0132307\\OneDrive - KU Leuven\\PhD\\RDR\\CISD2_Acta_Neuropathol_Comm"))]

for filename in file_list:
    print(filename)