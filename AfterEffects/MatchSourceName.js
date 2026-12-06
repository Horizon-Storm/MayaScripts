{

    if ( app.project.activeItem ) {

        var project = app.project;
        var comp = project.activeItem;
        var layers = comp.layers;

        // Loop through every layer in the active comp...
        for ( i = 1; i <= layers.length; i++ ) {

            var layer = comp.layer( i );
            var layerName = layer.name;
            var layerSourceName = layer.source.name;

            // If layer name doesn't match the sourcename (minus the psd filename and extension)...
            if ( layerName !== layerSourceName.split('/')[0] ) {

                /* 
                    Replaces the layername with [empty], which will force AE to use the source name. 
                    Stays in synch with Photoshop...
                */

                // layer.name = '';

                /* 
                    Replaces the current filename with the first half of the source name. 
                    Doesn't stay in synch with Photoshop...
                */

                layer.name = layerSourceName.split('/')[0];

            }

        }

    }

}