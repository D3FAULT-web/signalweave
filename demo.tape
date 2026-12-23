Output cli_demo.gif
Set Shell "bash"
Set Width 1100
Set Height 570
Set FontSize 21
Set TypingSpeed 30ms
Hide
Type "export PS1='$ ' SIGNAL_DB=$(mktemp -d)/signal.db"
Enter
Sleep 500ms
Type "clear"
Enter
Sleep 300ms
Show
Type "python cli.py ingest --simulate --count 400 --rate 100"
Enter
Sleep 7s
