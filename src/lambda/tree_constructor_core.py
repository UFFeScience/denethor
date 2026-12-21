#
# ALIGNMENT AND PHYLOGENETIC TREE CONSTRUCTION
# REMEMBER:
# 
# - ClustalW must be installed
# - Protein sequences are read from the directory given in `input_path`
# - The format of the output is given in `OUTPUT_FORMAT`
# 
# IMPORTS AND BASE DIRECTORY
#
import os, shutil, timeit
from Bio.Align.Applications import ClustalwCommandline
from Bio import AlignIO, Phylo, SeqIO
from Bio.Phylo.TreeConstruction import DistanceCalculator, DistanceTreeConstructor

       
## VALIDATORS ##
# Checks that all the sequences are valid proteins in FASTA format
def validate_sequences(file_path):
    # Valid characters of a protein sequence.
    valid_characters = set('ACDEFGHIKLMNPQRSTVWY')
    try:
        with open(file_path, 'r') as file:
            for line in file:
                if line.startswith('>'):
                    continue  # Skip the header line
                sequence = line.strip()
                if not set(sequence).issubset(valid_characters):
                    return False
    except FileNotFoundError:
        print(f'O arquivo {file_path} não foi encontrado.')
        return False

    return True

def duplicate_names(file_path):
    name_count = {}
    try:
        for record in SeqIO.parse(file_path, 'fasta'):
            name = record.id
            name_count[name] = name_count.get(name, 0) + 1
            if name_count[name] > 1:
                return True
    except FileNotFoundError:
        print(f'O arquivo {file_path} não foi encontrado.')
        return False

    return False


## SEQUENCE HANDLING ##
def remove_pipe(name, path_in_fasta, path_tmp):
    sequences = list(SeqIO.parse(path_in_fasta, 'fasta'))
    # Dictionary of the unique sequences
    unique_sequences = {}
    # Iterate over the sequences of the input file
    for sequence in sequences:
        # Check whether the sequence is already in the dictionary of unique sequences
        if str(sequence.seq) not in unique_sequences:
            # If the sequence is unique, store it in the dictionary
            unique_sequences[str(sequence.seq)] = sequence
    # List of the unique sequences
    unique_sequences_list = list(unique_sequences.values())
    # Save the unique sequences to an output file
    output_file_tmp_nopipe = os.path.join(path_tmp, f'{name}_NoPipe')
    SeqIO.write(unique_sequences_list, output_file_tmp_nopipe, 'fasta')
    return output_file_tmp_nopipe


## CONSTRUCTOR ##
# More on Biopython applications and ClustalwCommandline: https://biopython.org/docs/1.76/api/Bio.Align.Applications.html
def tree_constructor(input_files: list, input_path: str, tmp_path: str, output_path: str, clustalw_path: str, data_format: str):
    
    start_time = timeit.default_timer()

    match data_format:
        case 'nexus':
            file_format = 'nexus' # Nexus: 'nexus'
        case 'newick':
            file_format = 'nwk' # Newick: 'nwk'
    
    if not isinstance(input_files, list):
        input_files = [input_files]
        
    produced_files = []
    
    for file in input_files:
        input_file_name = os.path.basename(file)
        
        # default relative paths of the directory
        fasta_file = os.path.join(input_path, input_file_name)
        aln_file  = os.path.join(tmp_path, f'{input_file_name}.aln')
        dnd_file  = os.path.join(tmp_path, f'{input_file_name}.dnd')
        tree_file_name = f'tree_{input_file_name}.{file_format}'
        tree_file = os.path.join(output_path, f'tree_{input_file_name}.{file_format}')

        # In case of duplicated names or invalid sequences
        if duplicate_names(fasta_file) or not(validate_sequences(fasta_file)):
            fasta_file = remove_pipe(input_file_name, fasta_file, tmp_path)

        # Run ClustalW to align the sequences without the command line.
        if not os.path.exists(clustalw_path):
            raise FileNotFoundError(f'Sorry, directory {clustalw_path} do not exist.')
            
        clustalw_bin = os.path.join(clustalw_path,'clustalw2')
        clustalw_cline = ClustalwCommandline(clustalw_bin, infile=fasta_file, outfile=aln_file)
        
        '''
        Clustalw_cline() writes 2 output files by default

        In this case:
        - ORTHOMCL256.aln: the aligned sequences of ORTHOMCL256 in Clustal format
        - ORTHOMCL256.dnd: the hierarchical clustering of the aligned sequences.
        '''
        # Runs ClustalW with the parameters of the ClustalwCommandline object and returns the output as a tuple of strings.
        clustalw_cline()

        # Move the .dnd output file (written next to the input file) to the results directory; shutil.move also
        # works when tmp_path is on another file system than the input files (os.rename does not)
        path_curr_dnd = f'{fasta_file}.dnd'
        shutil.move(path_curr_dnd, dnd_file)

        # Open the alignment file
        with open(aln_file, 'r') as handle:
            # The returned MultipleSeqAlignment object is stored in the variable.
            alignment = AlignIO.read(handle, 'clustal')

        # Distance matrix
        # 'identity': the distance between two sequences is measured by the number of identities, that is, the fraction of positions with the same nucleotide or amino acid.
        calculator = DistanceCalculator('identity')
        # Distance matrix of the sequences
        distance_matrix = calculator.get_distance(alignment)

        # Builds phylogenetic trees from distance matrices of the sequences.
        constructor = DistanceTreeConstructor()
        tree = constructor.nj(distance_matrix)

        # Save the tree
        Phylo.write(tree, tree_file, file_format)
        # print(f'Writing file {tree_file_name}')

        produced_files.append(tree_file_name)

    end_time = timeit.default_timer()
    duration_ms = (end_time - start_time) * 1000

    return produced_files, duration_ms
