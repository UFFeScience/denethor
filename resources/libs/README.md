# ClustalW 2.1

The `tree_constructor` activity of the example workflow aligns the sequences of each input file with ClustalW 2.1
(through Biopython's `ClustalwCommandline`) before it builds the tree. The binaries are kept here so that the
workflow runs without installing ClustalW: the Linux one goes into the `base_layer` of the Lambda functions and is
used directly on EC2 and locally.

| Folder | Files | Origin |
| --- | --- | --- |
| `clustalw-2.1-linux/` | `clustalw2`, `clustalw_help` | The official binary distribution `clustalw-2.1-linux-x86_64-libcppstatic.tar.gz` (2010-11-12), unchanged: both files are byte-identical to the two files of that archive. |
| `clustalw-2.1-windows/` | `clustalw2.exe`, `clustalw-help.txt` | ClustalW 2.1 for Windows. The help file is the same as the Linux one; the origin of the executable was not recorded. |

SHA-256 of the files:

```text
fa2cdb9ed5d7db4aa03eae2136921130ccba19d60238475903ca1d6e13923894  clustalw-2.1-linux/clustalw2
516caf1672c5f247ee99ce2ef918c8328af4280ea1fc7a1f6902a25c54c75552  clustalw-2.1-linux/clustalw_help
f96ab9536613827b454d371abde0fcc7185f40c5ecc9274a12ee9cfa19116ec7  clustalw-2.1-windows/clustalw2.exe
516caf1672c5f247ee99ce2ef918c8328af4280ea1fc7a1f6902a25c54c75552  clustalw-2.1-windows/clustalw-help.txt
```

## License

ClustalW is Copyright (c) 2007 Des Higgins, Julie Thompson and Toby Gibson, and is distributed under the GNU Lesser
General Public License, version 3 or later (the source distribution `clustalw-2.1.tar.gz` ships the license as
`COPYING` and `COPYING.LESSER`; Debian records the relicensing to LGPL-3+ in its package 2.1+lgpl-1). The binary
archives carry no license file, so the two texts are included here: [`COPYING.LESSER`](COPYING.LESSER) (LGPL 3) and
[`COPYING`](COPYING) (GPL 3, on which the LGPL is built).

ClustalW is a separate program, called as an external executable; it is not part of Denethor's code. Its source code
is available from the ClustalW site (<http://www.clustal.org/clustal2/>).

Reference: Larkin M. A. et al. Clustal W and Clustal X version 2.0. *Bioinformatics* 23(21):2947-2948, 2007.
doi:10.1093/bioinformatics/btm404.
