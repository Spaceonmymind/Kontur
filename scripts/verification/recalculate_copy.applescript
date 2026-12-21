on run argv
    set testPath to item 1 of argv
    if testPath does not contain "/KonturValidation/check-" then error "Validation copies only"
    tell application "Microsoft Excel"
        if (count workbooks) is not 0 then error "Close other books first"
        set bookCopy to open workbook workbook file name testPath update links 0
        try
            if (count workbooks) is not 1 then error "Another workbook is open"
            calculate full rebuild
            set kpis to value of range "D53:D58" of worksheet "ОФР + ОДДС" of bookCopy
            save bookCopy
            close bookCopy saving no
            return kpis
        on error issue
            close bookCopy saving no
            error issue
        end try
    end tell
end run
