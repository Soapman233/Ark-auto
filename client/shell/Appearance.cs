using System.Windows;
using System.Windows.Controls;
using System.Windows.Media;

namespace ArkAuto;

public partial class Shell
{
    bool dark;
    void ApplyTheme(bool night){
        dark=night;
        foreach(var (key,light,dim) in new[]{
            ("Success","#007C78","#56DCD2"),("Warning","#995B13","#F1BB79"),
            ("Banned","#FCEAE5","#472B29"),("Loan","#DFF3EE","#173D3D"),
            ("Canvas","#FFFFFF","#1D1E20"), ("Panel","#F7F8FA","#252629"),
            ("Text","#242528","#F0F1F3"), ("Muted","#62666E","#BCBFC5"),
            ("Line","#DCDDE1","#44474D"), ("Accent","#0075CD","#50B6FF"),
            ("Hover","#100078D4","#17FFFFFF"), ("Selected","#EAF4FF","#153954")
        })Resources[key]=BrushOf(night?dim:light);
        ThemeButton.Content=night?"\uE706":"\uE708";
        ThemeButton.ToolTip=night?"切换浅色模式":"切换深色模式";
        PinButton.Foreground=ColorOf(Topmost?"Accent":"Text");
    }
    void ToggleTheme(object sender,RoutedEventArgs e){
        ApplyTheme(!dark);
        prefs["theme"]=dark?"dark":"light";Save();
        LogRows.Children.Clear();
        foreach(var line in entries)RenderLog(line);
        LogView.ScrollToEnd();
    }
    void Pin(object sender,RoutedEventArgs e){
        Topmost=!Topmost;
        PinButton.Content=Topmost?"\uE77A":"\uE718";
        PinButton.ToolTip=Topmost?"取消置顶":"窗口置顶";
        PinButton.Foreground=ColorOf(Topmost?"Accent":"Text");
    }
    void AfterChanged(object sender,SelectionChangedEventArgs e){
        if(!IsLoaded||After.SelectedIndex<0)return;
        prefs["after"]=After.SelectedIndex; Save();
    }
    void AfterSettlement(){
        if(preview||closing)return;
        switch(After.SelectedIndex){
            case 1:WindowState=WindowState.Minimized;break;
            case 2:Close();break;
        }
    }
}
