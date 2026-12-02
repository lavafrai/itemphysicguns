package ru.lavafrai.svogame.itemphysicguns.editor;

import ru.lavafrai.svogame.itemphysicguns.pose.*;
import javax.swing.*;
import javax.swing.border.EmptyBorder;
import javax.swing.event.*;
import javax.swing.filechooser.FileNameExtensionFilter;
import java.awt.*;
import java.awt.event.*;
import java.awt.image.BufferedImage;
import java.nio.file.*;
import java.util.*;
import java.util.List;
import java.util.concurrent.*;
import java.util.function.Consumer;

final class StudioWindow {
    private final JFrame frame = new JFrame("Item Pose Studio");
    private final DefaultListModel<WorkerClient.Entry> model = new DefaultListModel<>();
    private final JList<WorkerClient.Entry> items = new JList<>(model);
    private final JTextField search = new JTextField();
    private final JLabel status = new JLabel("Загрузка реестра Forge…"), count = new JLabel(), title = new JLabel("Предметы");
    private final JButton save = new JButton("Сохранить"), reset = new JButton("Сбросить поправку");
    private final JCheckBox compare = new JCheckBox("Исходная поза");
    private final JButton auto = new JButton("Авто");
    private final JCheckBox wholeItem = new JCheckBox("Для всего типа предмета");
    private final JSlider[] sliders = new JSlider[7];
    private final JLabel[] numbers = new JLabel[7];
    private record Draft(Pose original, Pose edited) {}
    private final Map<String,Draft> drafts = new HashMap<>();
    private Map<String,Pose> saved;
    private List<WorkerClient.Entry> catalog = List.of();
    private WorkerClient.Entry selected;
    private final WorkerClient worker;
    private final Path file;
    private final ExecutorService io = Executors.newSingleThreadExecutor(r -> { var t=new Thread(r,"Pose preview"); t.setDaemon(true); return t; });
    private final Canvas viewport = new Canvas();
    private BufferedImage image;
    private String notice = "Загружается каталог…";
    private float yaw=32, elevation=22, zoom=1;
    private boolean syncing, busy, calculating;
    private long revision, selectionGeneration;

    static void open(WorkerClient worker, Path profiles) throws Exception {
        var saved=PoseFile.read(profiles);
        SwingUtilities.invokeLater(()->new StudioWindow(worker,profiles,saved).show());
    }
    private StudioWindow(WorkerClient worker, Path file, Map<String,Pose> saved) {
        this.worker=worker; this.file=file; this.saved=saved;
    }
    private void show() {
        frame.setDefaultCloseOperation(JFrame.DISPOSE_ON_CLOSE);
        frame.addWindowListener(new WindowAdapter() {
            @Override public void windowClosed(WindowEvent e) { io.shutdownNow(); }
        });
        var left = new JPanel(new BorderLayout(0,8));
        left.setBorder(new EmptyBorder(10,10,8,8)); left.setPreferredSize(new Dimension(275,400));
        search.putClientProperty("JTextField.placeholderText","Поиск");
        search.setToolTipText("Поиск по названию и ID");
        var searchPanel = new JPanel(new BorderLayout(0,5));
        searchPanel.add(new JLabel("Поиск по названию или ID"),BorderLayout.NORTH);
        searchPanel.add(search,BorderLayout.CENTER);
        left.add(searchPanel,BorderLayout.NORTH);
        items.setSelectionMode(ListSelectionModel.SINGLE_SELECTION);
        items.setFixedCellHeight(40);
        var row = new JPanel(new GridLayout(2,1));
        row.setBorder(new EmptyBorder(1,6,1,6));
        var itemName = new JLabel();
        var itemHandle = new JLabel();
        itemHandle.setForeground(new Color(72,90,103));
        row.add(itemName);
        row.add(itemHandle);
        items.setCellRenderer((list,e,index,sel,focus)->{
            row.setBackground(sel?new Color(210,233,238):Color.WHITE);
            itemName.setText(e.name());
            itemHandle.setText(e.handle());
            row.setToolTipText(e.handle()); return row;
        });
        left.add(new JScrollPane(items),BorderLayout.CENTER); left.add(count,BorderLayout.SOUTH);
        items.addListSelectionListener(e->{ if (!e.getValueIsAdjusting()) select(items.getSelectedValue()); });
        search.getDocument().addDocumentListener(new DocumentListener() {
            public void insertUpdate(DocumentEvent e){ filter(); }
            public void removeUpdate(DocumentEvent e){ filter(); }
            public void changedUpdate(DocumentEvent e){ filter(); }
        });
        var controls = new JPanel(); controls.setLayout(new BoxLayout(controls,BoxLayout.Y_AXIS));
        controls.setBorder(new EmptyBorder(12,10,10,12)); controls.setPreferredSize(new Dimension(224,400));
        String[] labels={"Сдвиг X","Сдвиг Y","Сдвиг Z","Поворот X","Поворот Y","Поворот Z","Масштаб"};
        for (int i=0;i<sliders.length;i++) {
            var line=new JPanel(new BorderLayout()); line.add(new JLabel(labels[i]),BorderLayout.WEST);
            numbers[i]=new JLabel(); line.add(numbers[i],BorderLayout.EAST); line.setMaximumSize(new Dimension(500,20));
            controls.add(line);
            boolean angle=i>=3 && i<=5;
            sliders[i]=new JSlider(i==6?1:angle?-1800:-1000,i==6?4000:angle?1800:1000,i==6?1000:0);
            sliders[i].setMaximumSize(new Dimension(500,30)); controls.add(sliders[i]);
            final int field=i;
            sliders[i].addChangeListener(e->edit(field));
        }
        auto.setToolTipText("Поставить предмет на землю и центрировать над осью вращения");
        auto.addActionListener(e -> autoPlace());
        for(var button : List.of(wholeItem,compare,auto,save,reset)) { button.setAlignmentX(Component.LEFT_ALIGNMENT); controls.add(button); }
        wholeItem.addActionListener(e->{sync(); invalidateFrame();});
        compare.addActionListener(e->invalidateFrame());
        reset.addActionListener(e->{
            if (selected != null) setDraft(profileKey().equals(selected.id()) ? Pose.IDENTITY :
                saved.getOrDefault(selected.id(), Pose.IDENTITY));
        });
        save.addActionListener(e->save());
        frame.getRootPane().registerKeyboardAction(e->save(),KeyStroke.getKeyStroke("control S"),JComponent.WHEN_IN_FOCUSED_WINDOW);
        var center=new JPanel(new BorderLayout());
        title.setBorder(new EmptyBorder(6,10,6,8)); center.add(title,BorderLayout.NORTH); center.add(viewport,BorderLayout.CENTER);
        var hint=new JLabel("Перетащите для вращения · Колесо для масштаба");
        hint.setBorder(new EmptyBorder(4,8,4,4)); center.add(hint,BorderLayout.SOUTH);
        var bar=new JToolBar(); bar.setFloatable(false);
        var add=new JButton("Добавить JAR…"); add.addActionListener(e->addMods()); bar.add(add);
        var refresh=new JButton("Обновить каталог"); refresh.addActionListener(e->load(true)); bar.add(refresh);
        var open=new JButton("Открыть по ID / NBT…"); open.addActionListener(e->openStack()); bar.add(open);
        var root=new JPanel(new BorderLayout()); root.add(bar,BorderLayout.NORTH); root.add(left,BorderLayout.WEST);
        root.add(center,BorderLayout.CENTER); root.add(controls,BorderLayout.EAST);
        status.setBorder(new EmptyBorder(5,12,5,12)); root.add(status,BorderLayout.SOUTH);
        frame.setContentPane(root); frame.setMinimumSize(new Dimension(800,520)); frame.setSize(1180,720);
        frame.setLocationByPlatform(true); frame.setVisible(true);
        load(false);
    }
    private void openStack() {
        String input=JOptionPane.showInputDialog(frame,"ID предмета с необязательным SNBT",selected==null?"":selected.id());
        if(input==null || input.isBlank()) return;
        async(()->worker.resolve(input.strip()),entry->{
            if (!catalog.contains(entry)) { var list=new ArrayList<>(catalog); list.add(entry); catalog=list; }
            search.setText(""); filter(); items.setSelectedValue(entry,true);
        });
    }
    private void addMods() {
        var chooser=new JFileChooser(); chooser.setMultiSelectionEnabled(true);
        chooser.setFileFilter(new FileNameExtensionFilter("Forge mod (*.jar)","jar"));
        if (chooser.showOpenDialog(frame)!=JFileChooser.APPROVE_OPTION) return;
        try {
            var dest=Files.createDirectories(worker.modDirectory());
            for(var f:chooser.getSelectedFiles()) Files.copy(f.toPath(),dest.resolve(f.getName()));
            status.setText("JAR добавлены в " + dest + ". Перезапустите runItemEditor для загрузки модов.");
        } catch(Exception e){ status.setText(e.getMessage()); }
    }
    private void load(boolean refresh) {
        status.setText("Загрузка реестра Forge…");
        async(()->worker.list(refresh), list->{catalog=list; filter(); status.setText("Каталог загружен");});
    }
    private void filter() {
        var old=selected;
        String q=search.getText().strip().toLowerCase(Locale.ROOT);
        model.clear();
        model.addAll(q.isEmpty() ? catalog :
            catalog.stream().filter(e -> e.toString().toLowerCase(Locale.ROOT).contains(q)).toList());
        int index=old==null?-1:model.indexOf(old);
        if (index<0 && q.isEmpty()) {
            for (int i=0;i<model.size();i++) if ("minecraft:iron_ingot".equals(model.get(i).handle())) { index=i; break; }
        }
        if (!model.isEmpty()) items.setSelectedIndex(Math.max(0,index));
        if (index>=0) items.ensureIndexIsVisible(index);
        count.setText(model.size()+" / "+catalog.size());
    }
    private void select(WorkerClient.Entry e) {
        selected=e; image=null; notice=e==null?"Нет предметов":"Рендер…";
        title.setText(e==null?"Предметы":e.name()); title.setToolTipText(e==null?null:e.handle());
        selectionGeneration++;
        sync(); invalidateFrame(); viewport.repaint();
    }
    private Pose current() {
        if(selected==null) return Pose.IDENTITY;
        Draft draft = drafts.get(profileKey());
        return draft == null ? PoseTable.effective(saved, profileKey(), selected.id()) : draft.edited();
    }
    private String profileKey() { return wholeItem.isSelected()?selected.id():selected.key(); }
    private void sync() {
        syncing=true;
        var values=Studio.JSON.toJsonTree(current()).getAsJsonObject();
        for(int i=0;i<7;i++) {
            float v=values.get(Studio.FIELDS.get(i)).getAsFloat();
            int raw=Math.round(v*(i>=3 && i<6 ? 10 : 1000));
            sliders[i].setMinimum(Math.min(sliders[i].getMinimum(),raw));
            sliders[i].setMaximum(Math.max(sliders[i].getMaximum(),raw));
            sliders[i].setValue(raw); sliders[i].setEnabled(selected!=null);
            numbers[i].setText(Float.toString(v)+(i>=3 && i<6?"°":""));
        }
        syncing=false; save.setEnabled(selected!=null && drafts.containsKey(profileKey())); reset.setEnabled(selected!=null);
        auto.setEnabled(selected != null && !calculating);
    }
    private void autoPlace() {
        if (selected == null || calculating) return;
        long selection = selectionGeneration;
        String key = profileKey(), handle = selected.handle();
        Pose draft = current();
        calculating = true;
        auto.setEnabled(false);
        status.setText("Вычисляется положение по силуэту…");
        io.submit(() -> {
            try {
                var result = worker.autoPlace(handle, draft);
                SwingUtilities.invokeLater(() -> {
                    if (selection != selectionGeneration || !key.equals(profileKey()) || !draft.equals(current())) return;
                    if (draft.equals(result)) {
                        compare.setSelected(false);
                        invalidateFrame();
                        status.setText("Предмет уже выровнен");
                    } else setDraft(result);
                });
            } catch (Exception ex) {
                SwingUtilities.invokeLater(() -> {
                    if (selection == selectionGeneration) status.setText(ex.getMessage());
                });
            } finally {
                SwingUtilities.invokeLater(() -> { calculating = false; sync(); });
            }
        });
    }
    private void setDraft(Pose pose) {
        String key = profileKey();
        drafts.compute(key, (k, draft) -> new Draft(draft == null ? PoseTable.effective(saved, k, selected.id()) : draft.original(), pose));
        compare.setSelected(false); sync();
        status.setText("Есть несохранённая поправка"); invalidateFrame();
    }
    private void edit(int i) {
        if (syncing || selected==null) return;
        var values=Studio.JSON.toJsonTree(current()).getAsJsonObject();
        values.addProperty(Studio.FIELDS.get(i),sliders[i].getValue()/(i>=3 && i<6 ? 10f : 1000f));
        setDraft(PoseTable.decode(values));
    }
    private void save() {
        if(selected==null || !drafts.containsKey(profileKey())) return;
        try {
            Pose pose = current();
            String key = profileKey(), id = selected.id();
            Pose previous = drafts.get(key).original();
            PoseFile.update(file, key, id, table -> {
                Pose onDisk = PoseTable.effective(table, key, id);
                if (!onDisk.equals(previous)) {
                    drafts.put(key, new Draft(onDisk, pose));
                    throw new ConcurrentModificationException("Поза изменилась на диске. Чтобы заменить её своим вариантом, нажмите «Сохранить» ещё раз.");
                }
                return pose;
            });
            saved = PoseFile.read(file);
            drafts.remove(profileKey());
            sync();
            invalidateFrame();
            status.setText("Сохранено   "+file);
        } catch(Exception e){ status.setText(e.getMessage()); }
    }
    private <T> void async(Callable<T> work, Consumer<T> done) {
        io.submit(()->{try { var value=work.call(); SwingUtilities.invokeLater(()->done.accept(value)); }
            catch(Exception e){SwingUtilities.invokeLater(()->{notice=e.getMessage(); status.setText(notice); viewport.repaint();});}});
    }
    private void invalidateFrame() {
        revision++;
        requestFrame();
    }

    private void requestFrame() {
        if (busy || selected == null || !frame.isDisplayable() || viewport.getWidth()<64 || viewport.getHeight()<64) return;
        long version = revision;
        long selection = selectionGeneration;
        busy = true;
        var item=selected.handle(); var pose=compare.isSelected()?Pose.IDENTITY:current();
        int w=Math.min(2048,viewport.getWidth()), h=Math.min(2048,viewport.getHeight());
        float y=yaw, el=elevation, z=zoom;
        io.submit(()->{
            BufferedImage result=null; String error=null;
            try { result=worker.preview(item,pose,w,h,y,el,z); }
            catch(Exception e){ error=e.getMessage(); }
            var img=result; var msg=error;
            SwingUtilities.invokeLater(()->{
                busy = false;
                if (!frame.isDisplayable()) return;
                // Present completed motion frames even if the pointer has already moved again.
                if (selection == selectionGeneration) {
                    image=img;
                    notice=msg;
                    if(msg!=null) status.setText(msg);
                    viewport.repaint();
                }
                if (revision != version) requestFrame();
            });
        });
    }
    private final class Canvas extends JPanel {
        Canvas() {
            setBackground(new Color(33,43,54));
            var mouse=new MouseAdapter() {
                int x,y;
                @Override public void mousePressed(MouseEvent e){x=e.getX(); y=e.getY();}
                @Override public void mouseDragged(MouseEvent e){yaw+=(e.getX()-x)*.6f;
                    elevation=Math.max(-80,Math.min(89,elevation+(e.getY()-y)*.5f));
                    x=e.getX(); y=e.getY(); invalidateFrame();}
                @Override public void mouseWheelMoved(MouseWheelEvent e){
                    zoom=Math.max(.15f,Math.min(6f,zoom*(float)Math.pow(1.13,-e.getPreciseWheelRotation()))); invalidateFrame();}
            };
            addMouseListener(mouse); addMouseMotionListener(mouse); addMouseWheelListener(mouse);
            addComponentListener(new ComponentAdapter(){public void componentResized(ComponentEvent e){invalidateFrame();}});
        }
        @Override protected void paintComponent(Graphics g) {
            super.paintComponent(g);
            if(image!=null) g.drawImage(image,0,0,getWidth(),getHeight(),null);
            else if(notice!=null){g.setColor(Color.WHITE);g.drawString(notice,16,30);}
        }
    }
}
